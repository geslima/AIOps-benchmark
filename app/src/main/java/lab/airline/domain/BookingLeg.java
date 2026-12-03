package lab.airline.domain;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.FetchType;
import jakarta.persistence.Id;
import jakarta.persistence.JoinColumn;
import jakarta.persistence.ManyToOne;
import jakarta.persistence.Table;

@Entity
@Table(name = "booking_leg")
public class BookingLeg {

    @Id
    @Column(name = "booking_leg_id")
    private Integer id;

    @ManyToOne(fetch = FetchType.LAZY)
    @JoinColumn(name = "booking_id", columnDefinition = "int4")
    private Booking booking;

    @ManyToOne(fetch = FetchType.LAZY)
    @JoinColumn(name = "flight_id")
    private Flight flight;

    @Column(name = "leg_num")
    private Integer legNumber;

    @Column(name = "is_returning")
    private Boolean returning;

    protected BookingLeg() {
    }

    public Integer getId() {
        return id;
    }

    public Booking getBooking() {
        return booking;
    }

    public Flight getFlight() {
        return flight;
    }

    public Integer getLegNumber() {
        return legNumber;
    }

    public Boolean getReturning() {
        return returning;
    }
}
