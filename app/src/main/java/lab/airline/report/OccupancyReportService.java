package lab.airline.report;

import jakarta.persistence.EntityManager;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import lab.airline.domain.Aircraft;
import lab.airline.domain.AirportRepository;
import lab.airline.domain.BoardingPass;
import lab.airline.domain.Flight;
import lab.airline.domain.Passenger;
import lab.airline.report.OccupancyReport.FlightOccupancy;
import lab.airline.report.OccupancyReport.PassengerOnBoard;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class OccupancyReportService {

    private static final String BOARDING_PASSES_OF_DAY = """
            select bp from BoardingPass bp
            join fetch bp.passenger p
            join fetch bp.bookingLeg bl
            join fetch bl.flight f
            join fetch f.departureAirport d
            join fetch f.arrivalAirport
            left join fetch f.aircraft
            where d.code = :airport
              and f.scheduledDeparture >= :start
              and f.scheduledDeparture < :end
            order by f.scheduledDeparture, f.id, p.id
            """;

    private final EntityManager entityManager;
    private final AirportRepository airports;

    public OccupancyReportService(EntityManager entityManager, AirportRepository airports) {
        this.entityManager = entityManager;
        this.airports = airports;
    }

    @Transactional(readOnly = true)
    public Optional<OccupancyReport> build(String airport, LocalDate from, LocalDate to) {
        if (!airports.existsById(airport)) {
            return Optional.empty();
        }
        Map<Integer, FlightTally> tallies = new LinkedHashMap<>();
        for (LocalDate day = from; !day.isAfter(to); day = day.plusDays(1)) {
            List<BoardingPass> passes = entityManager.createQuery(BOARDING_PASSES_OF_DAY, BoardingPass.class)
                    .setParameter("airport", airport)
                    .setParameter("start", startOf(day))
                    .setParameter("end", startOf(day.plusDays(1)))
                    .getResultList();
            for (BoardingPass pass : passes) {
                Flight flight = pass.getBookingLeg().getFlight();
                tallies.computeIfAbsent(flight.getId(), id -> new FlightTally(flight)).add(pass);
            }
        }
        List<FlightOccupancy> details = tallies.values().stream().map(FlightTally::toOccupancy).toList();
        return Optional.of(new OccupancyReport(
                airport,
                from,
                to,
                details.size(),
                details.stream().mapToInt(FlightOccupancy::passengers).sum(),
                details.stream().mapToInt(FlightOccupancy::boarded).sum(),
                details));
    }

    private static Instant startOf(LocalDate day) {
        return day.atStartOfDay(ZoneOffset.UTC).toInstant();
    }

    private static final class FlightTally {

        private final Flight flight;
        private final List<PassengerOnBoard> passengers = new ArrayList<>();
        private int boarded;

        FlightTally(Flight flight) {
            this.flight = flight;
        }

        void add(BoardingPass pass) {
            Passenger passenger = pass.getPassenger();
            passengers.add(new PassengerOnBoard(
                    passenger.getId(),
                    passenger.getFirstName(),
                    passenger.getLastName(),
                    pass.getSeat(),
                    pass.getBoardingTime(),
                    pass.getPrecheck()));
            if (pass.getBoardingTime() != null) {
                boarded++;
            }
        }

        FlightOccupancy toOccupancy() {
            Aircraft aircraft = flight.getAircraft();
            return new FlightOccupancy(
                    flight.getId(),
                    flight.getFlightNo(),
                    flight.getScheduledDeparture(),
                    flight.getArrivalAirport().getCode(),
                    aircraft == null ? null : aircraft.getModel(),
                    passengers.size(),
                    boarded,
                    passengers);
        }
    }
}
