package lab.airline.domain;

import java.util.List;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;

public interface BookingLegRepository extends JpaRepository<BookingLeg, Integer> {

    @Query("""
            select bl from BookingLeg bl
            join fetch bl.flight f
            join fetch f.departureAirport
            join fetch f.arrivalAirport
            left join fetch f.aircraft
            where bl.booking.id = :bookingId
            order by bl.legNumber, bl.id
            """)
    List<BookingLeg> findWithFlightsByBookingId(Long bookingId);
}
