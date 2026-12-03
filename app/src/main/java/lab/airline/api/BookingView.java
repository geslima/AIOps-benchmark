package lab.airline.api;

import java.math.BigDecimal;
import java.util.List;
import lab.airline.domain.Account;
import lab.airline.domain.Booking;
import lab.airline.domain.BookingLeg;
import lab.airline.domain.Passenger;

public record BookingView(
        String bookingRef,
        String bookingName,
        String email,
        String phone,
        BigDecimal price,
        String accountLogin,
        List<Leg> legs,
        List<PassengerView> passengers) {

    public record Leg(Integer legNumber, Boolean returning, FlightView flight) {
    }

    static BookingView of(Booking booking, List<BookingLeg> legs, List<Passenger> passengers) {
        Account account = booking.getAccount();
        return new BookingView(
                booking.getBookingRef(),
                booking.getBookingName(),
                booking.getEmail(),
                booking.getPhone(),
                booking.getPrice(),
                account == null ? null : account.getLogin(),
                legs.stream()
                        .map(leg -> new Leg(leg.getLegNumber(), leg.getReturning(), FlightView.of(leg.getFlight())))
                        .toList(),
                passengers.stream().map(PassengerView::of).toList());
    }
}
