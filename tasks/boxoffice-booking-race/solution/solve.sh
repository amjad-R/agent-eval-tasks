#!/bin/bash
set -euo pipefail

# One lock guards the inventory and is never held while the pricer runs.
# A quote is taken against a counter of changes to the event and only used
# if nothing changed meanwhile; otherwise it is taken again. Keys in flight
# are tracked so a duplicate waits for the first attempt and retries only
# if that one failed.
cat > /srv/boxoffice/booking/booking.go <<'GO'
package booking

import (
	"context"
	"errors"
	"fmt"
	"sync"
)

var (
	ErrBadRequest   = errors.New("booking: bad request")
	ErrUnknownEvent = errors.New("booking: unknown event")
	ErrSoldOut      = errors.New("booking: not enough seats left")
	ErrKeyReused    = errors.New("booking: key already used for a different request")
	ErrNotFound     = errors.New("booking: no such booking")
)

// Pricer quotes the total price in cents of seats more seats for an event
// that already has sold seats taken.
type Pricer interface {
	Quote(ctx context.Context, event string, sold, seats int) (int64, error)
}

// Request is one attempt to book seats.
type Request struct {
	Key    string
	Event  string
	Seats  int
	Holder string
}

// Booking is a booking that took effect.
type Booking struct {
	ID         string
	Key        string
	Event      string
	Seats      int
	Holder     string
	SoldBefore int
	PriceCents int64
}

type event struct {
	capacity int
	sold     int
	// changes counts every change to sold; a quote taken at one value is
	// only used if it is still the current one.
	changes uint64
	live    []Booking
}

type attempt struct {
	req  Request
	done chan struct{}
	ok   bool
	b    Booking
}

// Service holds the seat inventory for a set of events. mu guards all of its
// state and is never held while the Pricer runs.
type Service struct {
	pricer Pricer

	mu     sync.Mutex
	events map[string]*event
	where  map[string]string // booking ID -> event
	keys   map[string]*attempt
	nextID int
}

// New returns a Service selling the events in capacity, each with the given
// number of seats.
func New(p Pricer, capacity map[string]int) *Service {
	s := &Service{
		pricer: p,
		events: make(map[string]*event, len(capacity)),
		where:  make(map[string]string),
		keys:   make(map[string]*attempt),
	}
	for name, n := range capacity {
		s.events[name] = &event{capacity: n}
	}
	return s
}

// Book takes seats for r.Holder.
func (s *Service) Book(ctx context.Context, r Request) (Booking, error) {
	if r.Key == "" || r.Holder == "" || r.Seats < 1 {
		return Booking{}, ErrBadRequest
	}

	s.mu.Lock()
	ev, ok := s.events[r.Event]
	if !ok {
		s.mu.Unlock()
		return Booking{}, ErrUnknownEvent
	}
	var mine *attempt
	for mine == nil {
		a, seen := s.keys[r.Key]
		if !seen {
			mine = &attempt{req: r, done: make(chan struct{})}
			s.keys[r.Key] = mine
			break
		}
		if a.req != r {
			s.mu.Unlock()
			return Booking{}, ErrKeyReused
		}
		if a.ok {
			b := a.b
			s.mu.Unlock()
			return b, nil
		}
		s.mu.Unlock()
		select {
		case <-a.done:
		case <-ctx.Done():
			return Booking{}, ctx.Err()
		}
		s.mu.Lock()
	}

	fail := func(err error) (Booking, error) {
		delete(s.keys, r.Key)
		close(mine.done)
		s.mu.Unlock()
		return Booking{}, err
	}

	for {
		if err := ctx.Err(); err != nil {
			return fail(err)
		}
		if ev.capacity-ev.sold < r.Seats {
			return fail(ErrSoldOut)
		}
		sold, changes := ev.sold, ev.changes
		s.mu.Unlock()

		price, err := s.pricer.Quote(ctx, r.Event, sold, r.Seats)

		s.mu.Lock()
		if err != nil {
			return fail(fmt.Errorf("quote for %s: %w", r.Event, err))
		}
		if err := ctx.Err(); err != nil {
			return fail(err)
		}
		if ev.changes != changes {
			continue
		}
		s.nextID++
		b := Booking{
			ID:         fmt.Sprintf("bk-%06d", s.nextID),
			Key:        r.Key,
			Event:      r.Event,
			Seats:      r.Seats,
			Holder:     r.Holder,
			SoldBefore: sold,
			PriceCents: price,
		}
		ev.sold += r.Seats
		ev.changes++
		ev.live = append(ev.live, b)
		s.where[b.ID] = r.Event
		mine.ok, mine.b = true, b
		close(mine.done)
		s.mu.Unlock()
		return b, nil
	}
}

// Cancel releases the seats of a booking.
func (s *Service) Cancel(id string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	name, ok := s.where[id]
	if !ok {
		return ErrNotFound
	}
	ev := s.events[name]
	for i, b := range ev.live {
		if b.ID == id {
			ev.live = append(ev.live[:i:i], ev.live[i+1:]...)
			ev.sold -= b.Seats
			ev.changes++
			delete(s.where, id)
			return nil
		}
	}
	return ErrNotFound
}

// Available reports how many seats of an event are still free.
func (s *Service) Available(name string) (int, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	ev, ok := s.events[name]
	if !ok {
		return 0, ErrUnknownEvent
	}
	return ev.capacity - ev.sold, nil
}

// Bookings lists the live bookings of an event, oldest first.
func (s *Service) Bookings(name string) ([]Booking, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	ev, ok := s.events[name]
	if !ok {
		return nil, ErrUnknownEvent
	}
	out := make([]Booking, len(ev.live))
	copy(out, ev.live)
	return out, nil
}
GO

cd /srv/boxoffice
gofmt -l booking | grep . && exit 1
go vet ./booking
