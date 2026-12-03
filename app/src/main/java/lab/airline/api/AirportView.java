package lab.airline.api;

import lab.airline.domain.Airport;

public record AirportView(
        String code,
        String name,
        String city,
        String timeZone,
        String continent,
        String isoCountry,
        String isoRegion,
        Boolean international) {

    static AirportView of(Airport airport) {
        return new AirportView(
                airport.getCode(),
                airport.getName(),
                airport.getCity(),
                airport.getTimeZone(),
                airport.getContinent(),
                airport.getIsoCountry(),
                airport.getIsoRegion(),
                airport.getInternational());
    }
}
