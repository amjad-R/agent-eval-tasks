// Package booking sells seats for venue events at prices that move with
// demand.
//
// Prices come from a Pricer. The price of a booking is whatever the Pricer
// quotes for that event, given how many of its seats are already taken at the
// moment the booking takes effect and how many seats the booking asks for.
// A booking takes effect in one step: its seats are taken and its price and
// SoldBefore are fixed at the same instant, and SoldBefore is the number of
// seats of that event that were taken just before. The seats taken for an
// event never exceed its capacity. When a request asks for
// more seats than are left, Book returns ErrSoldOut and nothing changes.
//
// Quotes can be slow; the Pricer usually calls out to another service. While
// a Quote is running for one Book call, every other call on the Service keeps
// going without waiting for it. That includes Book and Cancel on the same
// event, and Available and Bookings for any event. The one exception is a Book
// whose key matches a Book that is still in progress: it waits for that call
// to finish. If that call's booking took effect, the waiting call returns the
// same booking. If it did not, the waiting call makes its own attempt.
//
// Every Book carries a key chosen by the client. Repeating a request with a
// key that already produced a booking returns that same booking, with a nil
// error, even if the booking has been cancelled since. Using a key that
// produced a booking, or that belongs to a Book still in progress, with a
// different event, seat count or holder returns ErrKeyReused. A key whose
// attempt failed, for any reason, is free to use again.
//
// If the context passed to Book is done before the booking takes effect, Book
// returns the context's error and nothing changes. If the Pricer returns an
// error, Book returns that error (errors.Is matches it) and nothing changes.
// Requests with an empty key or holder, or with fewer than one seat, get
// ErrBadRequest. Events not passed to New get ErrUnknownEvent, from every
// method that takes an event.
//
// Cancel frees a booking's seats at once. Cancelling an unknown or already
// cancelled booking returns ErrNotFound. Bookings lists the bookings of an
// event that are still live, in the order they took effect; the slice belongs
// to the caller. Available is the capacity minus the seats taken.
//
// A Service is used from many goroutines at once, and every method may be
// called concurrently with any other.
package booking
