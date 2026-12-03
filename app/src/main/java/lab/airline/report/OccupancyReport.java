package lab.airline.report;

import java.time.Instant;
import java.time.LocalDate;
import java.util.List;

public record OccupancyReport(
        String airport,
        LocalDate from,
        LocalDate to,
        int flights,
        int passengers,
        int boarded,
        List<FlightOccupancy> details) {

    public record FlightOccupancy(
            Integer flightId,
            String flightNo,
            Instant scheduledDeparture,
            String arrivalAirport,
            String aircraftModel,
            int passengers,
            int boarded,
            List<PassengerOnBoard> passengerList) {
    }

    public record PassengerOnBoard(
            Integer passengerId,
            String firstName,
            String lastName,
            String seat,
            Instant boardingTime,
            Boolean precheck) {
    }
}
