package lab.airline.domain;

import java.time.Instant;
import java.util.List;
import java.util.Optional;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;

public interface FlightRepository extends JpaRepository<Flight, Integer> {

    @Query("""
            select f from Flight f
            join fetch f.departureAirport
            join fetch f.arrivalAirport
            left join fetch f.aircraft
            where f.id = :id
            """)
    Optional<Flight> findDetailedById(Integer id);

    @Query("""
            select f from Flight f
            join fetch f.departureAirport d
            join fetch f.arrivalAirport
            left join fetch f.aircraft
            where d.code = :airportCode
              and f.scheduledDeparture >= :from
              and f.scheduledDeparture < :to
            order by f.scheduledDeparture, f.id
            """)
    List<Flight> findDepartures(String airportCode, Instant from, Instant to);
}
