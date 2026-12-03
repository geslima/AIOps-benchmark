package lab.airline.domain;

import java.util.Optional;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;

public interface BookingRepository extends JpaRepository<Booking, Long> {

    @Query("select b from Booking b left join fetch b.account where b.bookingRef = :bookingRef")
    Optional<Booking> findByBookingRef(String bookingRef);
}
