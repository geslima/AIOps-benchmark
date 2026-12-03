package lab.airline.api;

import java.time.Instant;
import lab.airline.domain.Aircraft;
import lab.airline.domain.Flight;

public record FlightView(
        Integer id,
        String flightNo,
        String status,
        String departureAirport,
        String arrivalAirport,
        Instant scheduledDeparture,
        Instant scheduledArrival,
        Instant actualDeparture,
        Instant actualArrival,
        String aircraftCode,
        String aircraftModel) {

    static FlightView of(Flight flight) {
        Aircraft aircraft = flight.getAircraft();
        return new FlightView(
                flight.getId(),
                flight.getFlightNo(),
                flight.getStatus(),
                flight.getDepartureAirport().getCode(),
                flight.getArrivalAirport().getCode(),
                flight.getScheduledDeparture(),
                flight.getScheduledArrival(),
                flight.getActualDeparture(),
                flight.getActualArrival(),
                aircraft == null ? null : aircraft.getCode(),
                aircraft == null ? null : aircraft.getModel());
    }
}
