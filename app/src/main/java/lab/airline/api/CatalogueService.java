package lab.airline.api;

import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Optional;
import lab.airline.domain.AirportRepository;
import lab.airline.domain.BookingLegRepository;
import lab.airline.domain.BookingRepository;
import lab.airline.domain.FlightRepository;
import lab.airline.domain.PassengerRepository;
import org.springframework.data.domain.PageRequest;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
@Transactional(readOnly = true)
public class CatalogueService {

    static final int PASSENGER_PAGE_SIZE = 20;

    private final AirportRepository airports;
    private final FlightRepository flights;
    private final BookingRepository bookings;
    private final BookingLegRepository bookingLegs;
    private final PassengerRepository passengers;

    public CatalogueService(
            AirportRepository airports,
            FlightRepository flights,
            BookingRepository bookings,
            BookingLegRepository bookingLegs,
            PassengerRepository passengers) {
        this.airports = airports;
        this.flights = flights;
        this.bookings = bookings;
        this.bookingLegs = bookingLegs;
        this.passengers = passengers;
    }

    public Optional<AirportView> airport(String code) {
        return airports.findById(code).map(AirportView::of);
    }

    public Optional<FlightView> flight(int flightId) {
        return flights.findDetailedById(flightId).map(FlightView::of);
    }

    public Optional<List<FlightView>> departures(String airportCode, LocalDate date) {
        if (!airports.existsById(airportCode)) {
            return Optional.empty();
        }
        Instant from = date.atStartOfDay(ZoneOffset.UTC).toInstant();
        Instant to = date.plusDays(1).atStartOfDay(ZoneOffset.UTC).toInstant();
        return Optional.of(flights.findDepartures(airportCode, from, to).stream().map(FlightView::of).toList());
    }

    public Optional<BookingView> booking(String bookingRef) {
        return bookings.findByBookingRef(bookingRef)
                .map(booking -> BookingView.of(
                        booking,
                        bookingLegs.findWithFlightsByBookingId(booking.getId()),
                        passengers.findByBookingIdOrderByPassengerNo(booking.getId())));
    }

    public PassengerPage passengers(String lastName, int page) {
        return PassengerPage.of(passengers.findByLastNameStartingWithIgnoreCase(
                lastName, PageRequest.of(page, PASSENGER_PAGE_SIZE)));
    }
}
