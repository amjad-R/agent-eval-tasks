package booking

import (
	"context"
	"errors"
	"testing"
)

type flatPricer struct{ perSeat int64 }

func (p flatPricer) Quote(_ context.Context, _ string, sold, seats int) (int64, error) {
	return int64(seats) * (p.perSeat + int64(sold)*50), nil
}

func TestBookAndCancel(t *testing.T) {
	s := New(flatPricer{perSeat: 4000}, map[string]int{"jazz-0412": 10})
	ctx := context.Background()

	a, err := s.Book(ctx, Request{Key: "k1", Event: "jazz-0412", Seats: 2, Holder: "nadia"})
	if err != nil {
		t.Fatal(err)
	}
	if a.SoldBefore != 0 || a.PriceCents != 8000 {
		t.Fatalf("first booking: %+v", a)
	}
	b, err := s.Book(ctx, Request{Key: "k2", Event: "jazz-0412", Seats: 3, Holder: "omar"})
	if err != nil {
		t.Fatal(err)
	}
	if b.SoldBefore != 2 || b.PriceCents != 3*(4000+100) {
		t.Fatalf("second booking: %+v", b)
	}
	if n, _ := s.Available("jazz-0412"); n != 5 {
		t.Fatalf("available = %d", n)
	}
	if err := s.Cancel(a.ID); err != nil {
		t.Fatal(err)
	}
	if n, _ := s.Available("jazz-0412"); n != 7 {
		t.Fatalf("available after cancel = %d", n)
	}
	if err := s.Cancel(a.ID); !errors.Is(err, ErrNotFound) {
		t.Fatalf("second cancel: %v", err)
	}
}

func TestSoldOut(t *testing.T) {
	s := New(flatPricer{perSeat: 1000}, map[string]int{"quiz-night": 3})
	_, err := s.Book(context.Background(), Request{Key: "k", Event: "quiz-night", Seats: 4, Holder: "lea"})
	if !errors.Is(err, ErrSoldOut) {
		t.Fatalf("got %v", err)
	}
}

func TestRepeatKey(t *testing.T) {
	s := New(flatPricer{perSeat: 1000}, map[string]int{"quiz-night": 30})
	ctx := context.Background()
	r := Request{Key: "same", Event: "quiz-night", Seats: 1, Holder: "lea"}
	first, _ := s.Book(ctx, r)
	again, err := s.Book(ctx, r)
	if err != nil || again != first {
		t.Fatalf("repeat: %+v %v", again, err)
	}
	r.Seats = 2
	if _, err := s.Book(ctx, r); !errors.Is(err, ErrKeyReused) {
		t.Fatalf("reuse: %v", err)
	}
}
