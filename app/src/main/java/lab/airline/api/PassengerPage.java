package lab.airline.api;

import java.util.List;
import lab.airline.domain.Passenger;
import org.springframework.data.domain.Page;

public record PassengerPage(
        int page,
        int size,
        long totalElements,
        int totalPages,
        List<PassengerView> passengers) {

    static PassengerPage of(Page<Passenger> page) {
        return new PassengerPage(
                page.getNumber(),
                page.getSize(),
                page.getTotalElements(),
                page.getTotalPages(),
                page.getContent().stream().map(PassengerView::of).toList());
    }
}
