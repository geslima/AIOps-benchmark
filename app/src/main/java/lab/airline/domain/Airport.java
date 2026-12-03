package lab.airline.domain;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.type.SqlTypes;

@Entity
@Table(name = "airport")
public class Airport {

    @Id
    @JdbcTypeCode(SqlTypes.CHAR)
    @Column(name = "airport_code", length = 3)
    private String code;

    @Column(name = "airport_name")
    private String name;

    @Column(name = "city")
    private String city;

    @Column(name = "airport_tz")
    private String timeZone;

    @Column(name = "continent")
    private String continent;

    @Column(name = "iso_country")
    private String isoCountry;

    @Column(name = "iso_region")
    private String isoRegion;

    @Column(name = "intnl")
    private Boolean international;

    protected Airport() {
    }

    public String getCode() {
        return code;
    }

    public String getName() {
        return name;
    }

    public String getCity() {
        return city;
    }

    public String getTimeZone() {
        return timeZone;
    }

    public String getContinent() {
        return continent;
    }

    public String getIsoCountry() {
        return isoCountry;
    }

    public String getIsoRegion() {
        return isoRegion;
    }

    public Boolean getInternational() {
        return international;
    }
}
