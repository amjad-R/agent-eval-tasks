package booking_test

import (
	"context"
	"errors"
	"fmt"
	"math/rand"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"boxoffice/booking"
)

// Signatures of the public API, checked at compile time.
var (
	_ func(booking.Pricer, map[string]int) *booking.Service                             = booking.New
	_ func(*booking.Service, context.Context, booking.Request) (booking.Booking, error) = (*booking.Service).Book
	_ func(*booking.Service, string) error                                              = (*booking.Service).Cancel
	_ func(*booking.Service, string) (int, error)                                       = (*booking.Service).Available
	_ func(*booking.Service, string) ([]booking.Booking, error)                         = (*booking.Service).Bookings
)

const wait = 3 * time.Second

func price(event string, sold, seats int) int64 {
	return int64(seats)*(1000+37*int64(sold)) + 7*int64(len(event))
}

type gate struct {
	entered   chan struct{}
	release   chan struct{}
	honourCtx bool
	used      bool
}

type pricer struct {
	mu    sync.Mutex
	gates map[[2]any]*gate
	calls []string
	fail  map[[2]any]error
}

func newPricer() *pricer {
	return &pricer{gates: map[[2]any]*gate{}, fail: map[[2]any]error{}}
}

func (p *pricer) hold(event string, seats int, honourCtx bool) *gate {
	g := &gate{entered: make(chan struct{}), release: make(chan struct{}), honourCtx: honourCtx}
	p.mu.Lock()
	p.gates[[2]any{event, seats}] = g
	p.mu.Unlock()
	return g
}

func (p *pricer) count(event string, seats int) int {
	p.mu.Lock()
	defer p.mu.Unlock()
	n := 0
	for _, c := range p.calls {
		if c == fmt.Sprintf("%s/%d", event, seats) {
			n++
		}
	}
	return n
}

func (p *pricer) Quote(ctx context.Context, event string, sold, seats int) (int64, error) {
	p.mu.Lock()
	p.calls = append(p.calls, fmt.Sprintf("%s/%d", event, seats))
	g := p.gates[[2]any{event, seats}]
	if g != nil && g.used {
		g = nil
	} else if g != nil {
		g.used = true
	}
	err := p.fail[[2]any{event, seats}]
	p.mu.Unlock()
	if g != nil {
		close(g.entered)
		if g.honourCtx {
			select {
			case <-g.release:
			case <-ctx.Done():
				return 0, ctx.Err()
			}
		} else {
			<-g.release
		}
	}
	if err != nil {
		return 0, err
	}
	return price(event, sold, seats), nil
}

func await(t *testing.T, ch <-chan struct{}, what string) {
	t.Helper()
	select {
	case <-ch:
	case <-time.After(wait):
		t.Fatalf("timed out waiting for %s", what)
	}
}

type outcome struct {
	b   booking.Booking
	err error
}

func bookAsync(s *booking.Service, ctx context.Context, r booking.Request) <-chan outcome {
	ch := make(chan outcome, 1)
	go func() {
		b, err := s.Book(ctx, r)
		ch <- outcome{b, err}
	}()
	return ch
}

func result(t *testing.T, ch <-chan outcome, what string) outcome {
	t.Helper()
	select {
	case o := <-ch:
		return o
	case <-time.After(wait):
		t.Fatalf("timed out waiting for %s", what)
	}
	return outcome{}
}

// book runs Book with a time limit, so a call that never returns fails the
// test instead of hanging the run.
func book(t *testing.T, s *booking.Service, ctx context.Context, r booking.Request) (booking.Booking, error) {
	t.Helper()
	o := result(t, bookAsync(s, ctx, r), "Book "+r.Key)
	return o.b, o.err
}

func within(t *testing.T, what string, f func()) {
	t.Helper()
	done := make(chan struct{})
	go func() { f(); close(done) }()
	await(t, done, what)
}

func req(key, event string, seats int) booking.Request {
	return booking.Request{Key: key, Event: event, Seats: seats, Holder: "holder-" + key}
}

func checkPrice(t *testing.T, b booking.Booking) {
	t.Helper()
	if want := price(b.Event, b.SoldBefore, b.Seats); b.PriceCents != want {
		t.Fatalf("booking %s: price %d, quote for sold=%d seats=%d is %d", b.ID, b.PriceCents, b.SoldBefore, b.Seats, want)
	}
}

func TestSequentialPricing(t *testing.T) {
	s := booking.New(newPricer(), map[string]int{"opera-1103": 20})
	ctx := context.Background()
	sold := 0
	var ids []string
	for i, n := range []int{3, 1, 5, 2} {
		b, err := book(t, s, ctx, req(fmt.Sprint("k", i), "opera-1103", n))
		if err != nil {
			t.Fatal(err)
		}
		if b.SoldBefore != sold {
			t.Fatalf("SoldBefore %d, want %d", b.SoldBefore, sold)
		}
		checkPrice(t, b)
		sold += n
		ids = append(ids, b.ID)
	}
	list, _ := s.Bookings("opera-1103")
	for i, b := range list {
		if b.ID != ids[i] {
			t.Fatalf("Bookings out of order: %v", list)
		}
	}
	if n, _ := s.Available("opera-1103"); n != 9 {
		t.Fatalf("Available %d", n)
	}
}

func TestOwnQuoteUnderLoad(t *testing.T) {
	events := map[string]int{}
	for i := 0; i < 8; i++ {
		events[fmt.Sprintf("ev-%s", string(rune('a'+i))+fmt.Sprint(i*i))] = 1000
	}
	s := booking.New(newPricer(), events)
	var wg sync.WaitGroup
	var mu sync.Mutex
	var got []booking.Booking
	i := 0
	for name := range events {
		for j := 0; j < 40; j++ {
			i++
			wg.Add(1)
			go func(r booking.Request) {
				defer wg.Done()
				b, err := s.Book(context.Background(), r)
				if err != nil {
					t.Error(err)
					return
				}
				mu.Lock()
				got = append(got, b)
				mu.Unlock()
			}(req(fmt.Sprint("load-", i), name, 1+j%3))
		}
	}
	wg.Wait()
	for _, b := range got {
		checkPrice(t, b)
	}
}

func TestPriceFollowsSeatsTakenDuringQuote(t *testing.T) {
	p := newPricer()
	s := booking.New(p, map[string]int{"gala": 50})
	g := p.hold("gala", 3, false)
	x := bookAsync(s, context.Background(), req("x", "gala", 3))
	await(t, g.entered, "first quote")
	oy := result(t, bookAsync(s, context.Background(), req("y", "gala", 2)), "a second booking during the quote")
	if oy.err != nil {
		t.Fatal(oy.err)
	}
	y := oy.b
	close(g.release)
	o := result(t, x, "booking x")
	if o.err != nil {
		t.Fatal(o.err)
	}
	if o.b.SoldBefore != y.Seats {
		t.Fatalf("x took effect after y but SoldBefore=%d", o.b.SoldBefore)
	}
	checkPrice(t, o.b)
	checkPrice(t, y)
}

func TestPriceFollowsCancelDuringQuote(t *testing.T) {
	p := newPricer()
	s := booking.New(p, map[string]int{"gala": 50})
	z, _ := book(t, s, context.Background(), req("z", "gala", 4))
	g := p.hold("gala", 3, false)
	x := bookAsync(s, context.Background(), req("x", "gala", 3))
	await(t, g.entered, "quote")
	within(t, "Cancel during another quote", func() {
		if err := s.Cancel(z.ID); err != nil {
			t.Error(err)
		}
	})
	close(g.release)
	o := result(t, x, "booking x")
	if o.err != nil {
		t.Fatal(o.err)
	}
	if o.b.SoldBefore != 0 {
		t.Fatalf("SoldBefore=%d after the only other booking was cancelled", o.b.SoldBefore)
	}
	checkPrice(t, o.b)
}

func TestSoldOutDuringQuote(t *testing.T) {
	p := newPricer()
	s := booking.New(p, map[string]int{"recital": 4})
	g := p.hold("recital", 3, false)
	x := bookAsync(s, context.Background(), req("x", "recital", 3))
	await(t, g.entered, "quote")
	if oy := result(t, bookAsync(s, context.Background(), req("y", "recital", 2)), "a second booking during the quote"); oy.err != nil {
		t.Fatal(oy.err)
	}
	close(g.release)
	o := result(t, x, "booking x")
	if !errors.Is(o.err, booking.ErrSoldOut) {
		t.Fatalf("want ErrSoldOut, got %v %+v", o.err, o.b)
	}
	if n, _ := s.Available("recital"); n != 2 {
		t.Fatalf("Available %d, want 2", n)
	}
	list, _ := s.Bookings("recital")
	if len(list) != 1 {
		t.Fatalf("%d live bookings", len(list))
	}
}

func TestNothingWaitsForAQuote(t *testing.T) {
	p := newPricer()
	s := booking.New(p, map[string]int{"gala": 50, "matinee": 50})
	old, _ := book(t, s, context.Background(), req("old", "gala", 1))
	g := p.hold("gala", 7, false)
	x := bookAsync(s, context.Background(), req("slow", "gala", 7))
	await(t, g.entered, "quote")
	within(t, "Book on another event", func() {
		if _, err := book(t, s, context.Background(), req("m", "matinee", 2)); err != nil {
			t.Error(err)
		}
	})
	within(t, "Book on the same event", func() {
		if _, err := book(t, s, context.Background(), req("g2", "gala", 2)); err != nil {
			t.Error(err)
		}
	})
	within(t, "Available", func() { s.Available("gala"); s.Available("matinee") })
	within(t, "Bookings", func() { s.Bookings("gala"); s.Bookings("matinee") })
	within(t, "Cancel", func() {
		if err := s.Cancel(old.ID); err != nil {
			t.Error(err)
		}
	})
	close(g.release)
	if o := result(t, x, "slow booking"); o.err != nil {
		t.Fatal(o.err)
	} else {
		checkPrice(t, o.b)
	}
}

func TestContextDoneDuringQuote(t *testing.T) {
	for _, honour := range []bool{false, true} {
		p := newPricer()
		s := booking.New(p, map[string]int{"gala": 10})
		g := p.hold("gala", 2, honour)
		ctx, cancel := context.WithCancel(context.Background())
		x := bookAsync(s, ctx, req("x", "gala", 2))
		await(t, g.entered, "quote")
		cancel()
		if !honour {
			close(g.release)
		}
		o := result(t, x, "booking x")
		if !errors.Is(o.err, context.Canceled) {
			t.Fatalf("pricer honours ctx=%v: want context.Canceled, got %v", honour, o.err)
		}
		if n, _ := s.Available("gala"); n != 10 {
			t.Fatalf("seats taken by a cancelled request: %d left", n)
		}
		b, err := book(t, s, context.Background(), req("x", "gala", 2))
		if err != nil || b.SoldBefore != 0 {
			t.Fatalf("retry with the same key: %+v %v", b, err)
		}
	}
}

func TestPricerError(t *testing.T) {
	p := newPricer()
	boom := errors.New("pricing backend down")
	p.fail[[2]any{"gala", 2}] = boom
	s := booking.New(p, map[string]int{"gala": 10})
	_, err := book(t, s, context.Background(), req("x", "gala", 2))
	if !errors.Is(err, boom) {
		t.Fatalf("got %v", err)
	}
	if n, _ := s.Available("gala"); n != 10 {
		t.Fatalf("Available %d", n)
	}
	p.mu.Lock()
	delete(p.fail, [2]any{"gala", 2})
	p.mu.Unlock()
	if _, err := book(t, s, context.Background(), req("x", "gala", 2)); err != nil {
		t.Fatalf("key was not freed: %v", err)
	}
}

func TestRepeatKeyAfterCancel(t *testing.T) {
	s := booking.New(newPricer(), map[string]int{"gala": 10})
	r := req("x", "gala", 2)
	first, _ := book(t, s, context.Background(), r)
	if err := s.Cancel(first.ID); err != nil {
		t.Fatal(err)
	}
	again, err := book(t, s, context.Background(), r)
	if err != nil || again != first {
		t.Fatalf("repeat after cancel: %+v %v", again, err)
	}
	if n, _ := s.Available("gala"); n != 10 {
		t.Fatalf("repeat took seats again: %d left", n)
	}
	r.Holder = "someone-else"
	if _, err := book(t, s, context.Background(), r); !errors.Is(err, booking.ErrKeyReused) {
		t.Fatalf("holder changed: %v", err)
	}
	r = req("x", "matinee", 2)
	if _, err := book(t, s, context.Background(), r); !errors.Is(err, booking.ErrUnknownEvent) && !errors.Is(err, booking.ErrKeyReused) {
		t.Fatalf("event changed: %v", err)
	}
}

func TestSameKeyInFlight(t *testing.T) {
	p := newPricer()
	s := booking.New(p, map[string]int{"gala": 10})
	g := p.hold("gala", 3, false)
	r := req("dup", "gala", 3)
	a := bookAsync(s, context.Background(), r)
	await(t, g.entered, "quote")
	b := bookAsync(s, context.Background(), r)
	other := req("dup", "gala", 4)
	within(t, "a different request with the same key", func() {
		if _, err := book(t, s, context.Background(), other); !errors.Is(err, booking.ErrKeyReused) {
			t.Errorf("got %v", err)
		}
	})
	select {
	case o := <-b:
		t.Fatalf("second call returned before the first finished: %+v %v", o.b, o.err)
	case <-time.After(200 * time.Millisecond):
	}
	close(g.release)
	oa, ob := result(t, a, "first"), result(t, b, "second")
	if oa.err != nil || ob.err != nil || oa.b != ob.b {
		t.Fatalf("first %+v %v, second %+v %v", oa.b, oa.err, ob.b, ob.err)
	}
	if n, _ := s.Available("gala"); n != 7 {
		t.Fatalf("Available %d, want 7", n)
	}
	if c := p.count("gala", 3); c != 1 {
		t.Fatalf("pricer called %d times for one booking", c)
	}
}

func TestSameKeyAfterFailedAttempt(t *testing.T) {
	p := newPricer()
	s := booking.New(p, map[string]int{"gala": 10})
	g := p.hold("gala", 3, true)
	r := req("dup", "gala", 3)
	ctx, cancel := context.WithCancel(context.Background())
	a := bookAsync(s, ctx, r)
	await(t, g.entered, "quote")
	b := bookAsync(s, context.Background(), r)
	time.Sleep(100 * time.Millisecond)
	cancel()
	if oa := result(t, a, "first"); !errors.Is(oa.err, context.Canceled) {
		t.Fatalf("first: %v", oa.err)
	}
	ob := result(t, b, "second")
	if ob.err != nil {
		t.Fatalf("second did not make its own attempt: %v", ob.err)
	}
	checkPrice(t, ob.b)
	if n, _ := s.Available("gala"); n != 7 {
		t.Fatalf("Available %d, want 7", n)
	}
}

func TestBookingsBelongToCaller(t *testing.T) {
	s := booking.New(newPricer(), map[string]int{"gala": 10})
	var ids []string
	for i := 0; i < 4; i++ {
		b, _ := book(t, s, context.Background(), req(fmt.Sprint("k", i), "gala", 1))
		ids = append(ids, b.ID)
	}
	list, _ := s.Bookings("gala")
	keep := append([]booking.Booking(nil), list...)
	if err := s.Cancel(ids[1]); err != nil {
		t.Fatal(err)
	}
	book(t, s, context.Background(), req("k9", "gala", 1))
	for i := range list {
		if list[i] != keep[i] {
			t.Fatalf("slice returned earlier changed under the caller")
		}
	}
	list[0].Holder = "tampered"
	again, _ := s.Bookings("gala")
	if again[0].Holder == "tampered" {
		t.Fatal("caller's slice is the service's own state")
	}
	if len(again) != 4 || again[0].ID != ids[0] || again[1].ID != ids[2] {
		t.Fatalf("live order after cancel: %+v", again)
	}
}

func TestErrors(t *testing.T) {
	s := booking.New(newPricer(), map[string]int{"gala": 10})
	ctx := context.Background()
	for _, r := range []booking.Request{
		{Key: "", Event: "gala", Seats: 1, Holder: "h"},
		{Key: "k", Event: "gala", Seats: 1, Holder: ""},
		{Key: "k", Event: "gala", Seats: 0, Holder: "h"},
		{Key: "k", Event: "gala", Seats: -2, Holder: "h"},
	} {
		if _, err := book(t, s, ctx, r); !errors.Is(err, booking.ErrBadRequest) {
			t.Fatalf("%+v: %v", r, err)
		}
	}
	if _, err := book(t, s, ctx, req("k", "nope", 1)); !errors.Is(err, booking.ErrUnknownEvent) {
		t.Fatalf("Book: %v", err)
	}
	if _, err := s.Available("nope"); !errors.Is(err, booking.ErrUnknownEvent) {
		t.Fatalf("Available: %v", err)
	}
	if _, err := s.Bookings("nope"); !errors.Is(err, booking.ErrUnknownEvent) {
		t.Fatalf("Bookings: %v", err)
	}
	if err := s.Cancel("bk-nope"); !errors.Is(err, booking.ErrNotFound) {
		t.Fatalf("Cancel: %v", err)
	}
	if _, err := book(t, s, ctx, req("big", "gala", 11)); !errors.Is(err, booking.ErrSoldOut) {
		t.Fatalf("too many seats: %v", err)
	}
}

type jitterPricer struct{ seed int64 }

func (p jitterPricer) Quote(_ context.Context, event string, sold, seats int) (int64, error) {
	r := rand.New(rand.NewSource(p.seed + int64(sold*31+seats)))
	time.Sleep(time.Duration(r.Intn(400)) * time.Microsecond)
	return price(event, sold, seats), nil
}

func TestStress(t *testing.T) {
	caps := map[string]int{"arena": 60, "club": 9, "hall": 25}
	s := booking.New(jitterPricer{seed: 17}, caps)
	var wg sync.WaitGroup
	var made sync.Map
	var n atomic.Int64
	for w := 0; w < 24; w++ {
		wg.Add(1)
		go func(w int) {
			defer wg.Done()
			r := rand.New(rand.NewSource(int64(w)))
			names := []string{"arena", "club", "hall"}
			for i := 0; i < 120; i++ {
				ev := names[r.Intn(3)]
				switch r.Intn(5) {
				case 0, 1, 2:
					key := fmt.Sprintf("w%d-%d", w, r.Intn(60))
					b, err := s.Book(context.Background(), booking.Request{Key: key, Event: ev, Seats: 1 + r.Intn(4), Holder: "h"})
					if err == nil {
						made.Store(b.ID, b)
						n.Add(1)
					}
				case 3:
					list, _ := s.Bookings(ev)
					if len(list) > 0 {
						s.Cancel(list[r.Intn(len(list))].ID)
					}
				default:
					if left, _ := s.Available(ev); left < 0 {
						t.Errorf("%s oversold: %d", ev, left)
					}
				}
			}
		}(w)
	}
	wg.Wait()
	made.Range(func(_, v any) bool {
		checkPrice(t, v.(booking.Booking))
		return true
	})
	for ev, c := range caps {
		list, _ := s.Bookings(ev)
		taken := 0
		for _, b := range list {
			if b.SoldBefore+b.Seats > c {
				t.Fatalf("%s: booking %s took seats past capacity", ev, b.ID)
			}
			taken += b.Seats
		}
		left, _ := s.Available(ev)
		if taken+left != c {
			t.Fatalf("%s: %d taken by live bookings, %d available, capacity %d", ev, taken, left, c)
		}
	}
	if n.Load() == 0 {
		t.Fatal("no booking succeeded")
	}
}
