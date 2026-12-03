package lab.airline.api;

import lab.airline.domain.Passenger;

public record PassengerView(
        Integer id,
        String bookingRef,
        Integer passengerNo,
        String firstName,
        String lastName,
        Integer age) {

    static PassengerView of(Passenger passenger) {
        return new PassengerView(
                passenger.getId(),
                passenger.getBookingRef(),
                passenger.getPassengerNo(),
                passenger.getFirstName(),
                passenger.getLastName(),
                passenger.getAge());
    }
}
