package lab.airline.domain;

import java.util.List;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;

public interface PassengerRepository extends JpaRepository<Passenger, Integer> {

    Page<Passenger> findByLastNameStartingWithIgnoreCase(String lastName, Pageable pageable);

    List<Passenger> findByBookingIdOrderByPassengerNo(Long bookingId);
}
