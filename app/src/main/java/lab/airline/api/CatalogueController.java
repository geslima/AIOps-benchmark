package lab.airline.api;

import java.time.LocalDate;
import java.util.List;
import java.util.Locale;
import org.springframework.format.annotation.DateTimeFormat;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;

@RestController
@RequestMapping("/api")
public class CatalogueController {

    private final CatalogueService catalogue;

    public CatalogueController(CatalogueService catalogue) {
        this.catalogue = catalogue;
    }

    @GetMapping("/airports/{code}")
    public AirportView airport(@PathVariable String code) {
        return catalogue.airport(airportCode(code)).orElseThrow(CatalogueController::notFound);
    }

    @GetMapping("/airports/{code}/departures")
    public List<FlightView> departures(
            @PathVariable String code,
            @RequestParam @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate date) {
        return catalogue.departures(airportCode(code), date).orElseThrow(CatalogueController::notFound);
    }

    @GetMapping("/flights/{flightId}")
    public FlightView flight(@PathVariable int flightId) {
        return catalogue.flight(flightId).orElseThrow(CatalogueController::notFound);
    }

    @GetMapping("/bookings/{bookingRef}")
    public BookingView booking(@PathVariable String bookingRef) {
        return catalogue.booking(bookingRef).orElseThrow(CatalogueController::notFound);
    }

    @GetMapping("/passengers")
    public PassengerPage passengers(
            @RequestParam String lastName,
            @RequestParam(defaultValue = "0") int page) {
        if (lastName.isBlank() || page < 0) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        }
        return catalogue.passengers(lastName.strip(), page);
    }

    static String airportCode(String code) {
        return code.strip().toUpperCase(Locale.ROOT);
    }

    static ResponseStatusException notFound() {
        return new ResponseStatusException(HttpStatus.NOT_FOUND);
    }
}
