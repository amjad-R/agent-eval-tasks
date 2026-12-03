#!/bin/bash
set -euo pipefail

# Removes the data races only: the quote is no longer shared through a field,
# Available takes the lock and Bookings returns a copy. Missing on purpose:
# stale quotes, capacity at commit time, context after the quote, keys in flight.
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

// Service holds the seat inventory for a set of events.
type Service struct {
	pricer Pricer

	mu        sync.Mutex
	capacity  map[string]int
	sold      map[string]int
	bookings  map[string][]Booking
	byKey     map[string]Booking
	nextID    int
	lastQuote int64
}

// New returns a Service selling the events in capacity, each with the given
// number of seats.
func New(p Pricer, capacity map[string]int) *Service {
	s := &Service{
		pricer:   p,
		capacity: make(map[string]int, len(capacity)),
		sold:     make(map[string]int, len(capacity)),
		bookings: make(map[string][]Booking, len(capacity)),
		byKey:    make(map[string]Booking),
	}
	for ev, n := range capacity {
		s.capacity[ev] = n
	}
	return s
}

// Book takes seats for r.Holder.
func (s *Service) Book(ctx context.Context, r Request) (Booking, error) {
	if r.Key == "" || r.Holder == "" || r.Seats < 1 {
		return Booking{}, ErrBadRequest
	}
	capacity, ok := s.capacity[r.Event]
	if !ok {
		return Booking{}, ErrUnknownEvent
	}

	s.mu.Lock()
	if b, ok := s.byKey[r.Key]; ok {
		s.mu.Unlock()
		if b.Event != r.Event || b.Seats != r.Seats || b.Holder != r.Holder {
			return Booking{}, ErrKeyReused
		}
		return b, nil
	}
	sold := s.sold[r.Event]
	s.mu.Unlock()

	if sold+r.Seats > capacity {
		return Booking{}, ErrSoldOut
	}
	price, err := s.pricer.Quote(ctx, r.Event, sold, r.Seats)
	if err != nil {
		return Booking{}, fmt.Errorf("quote for %s: %w", r.Event, err)
	}

	s.mu.Lock()
	defer s.mu.Unlock()
	s.nextID++
	b := Booking{
		ID:         fmt.Sprintf("bk-%06d", s.nextID),
		Key:        r.Key,
		Event:      r.Event,
		Seats:      r.Seats,
		Holder:     r.Holder,
		SoldBefore: s.sold[r.Event],
		PriceCents: price,
	}
	s.sold[r.Event] += r.Seats
	s.bookings[r.Event] = append(s.bookings[r.Event], b)
	s.byKey[r.Key] = b
	return b, nil
}

// Cancel releases the seats of a booking.
func (s *Service) Cancel(id string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	for ev, list := range s.bookings {
		for i, b := range list {
			if b.ID == id {
				s.bookings[ev] = append(list[:i:i], list[i+1:]...)
				s.sold[ev] -= b.Seats
				return nil
			}
		}
	}
	return ErrNotFound
}

// Available reports how many seats of an event are still free.
func (s *Service) Available(event string) (int, error) {
	capacity, ok := s.capacity[event]
	if !ok {
		return 0, ErrUnknownEvent
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	return capacity - s.sold[event], nil
}

// Bookings lists the live bookings of an event.
func (s *Service) Bookings(event string) ([]Booking, error) {
	if _, ok := s.capacity[event]; !ok {
		return nil, ErrUnknownEvent
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	return append([]Booking(nil), s.bookings[event]...), nil
}
GO
