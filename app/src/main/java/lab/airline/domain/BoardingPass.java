package lab.airline.domain;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.FetchType;
import jakarta.persistence.Id;
import jakarta.persistence.JoinColumn;
import jakarta.persistence.ManyToOne;
import jakarta.persistence.Table;
import java.time.Instant;

@Entity
@Table(name = "boarding_pass")
public class BoardingPass {

    @Id
    @Column(name = "pass_id")
    private Integer id;

    @ManyToOne(fetch = FetchType.LAZY)
    @JoinColumn(name = "passenger_id", columnDefinition = "int8")
    private Passenger passenger;

    @ManyToOne(fetch = FetchType.LAZY)
    @JoinColumn(name = "booking_leg_id", columnDefinition = "int8")
    private BookingLeg bookingLeg;

    @Column(name = "seat")
    private String seat;

    @Column(name = "boarding_time")
    private Instant boardingTime;

    @Column(name = "precheck")
    private Boolean precheck;

    protected BoardingPass() {
    }

    public Integer getId() {
        return id;
    }

    public Passenger getPassenger() {
        return passenger;
    }

    public BookingLeg getBookingLeg() {
        return bookingLeg;
    }

    public String getSeat() {
        return seat;
    }

    public Instant getBoardingTime() {
        return boardingTime;
    }

    public Boolean getPrecheck() {
        return precheck;
    }
}
