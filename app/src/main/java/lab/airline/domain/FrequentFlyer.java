package lab.airline.domain;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;

@Entity
@Table(name = "frequent_flyer")
public class FrequentFlyer {

    @Id
    @Column(name = "frequent_flyer_id")
    private Integer id;

    @Column(name = "first_name")
    private String firstName;

    @Column(name = "last_name")
    private String lastName;

    @Column(name = "title")
    private String title;

    @Column(name = "card_num")
    private String cardNumber;

    @Column(name = "level")
    private Integer level;

    @Column(name = "award_points")
    private Integer awardPoints;

    protected FrequentFlyer() {
    }

    public Integer getId() {
        return id;
    }

    public String getFirstName() {
        return firstName;
    }

    public String getLastName() {
        return lastName;
    }

    public String getTitle() {
        return title;
    }

    public String getCardNumber() {
        return cardNumber;
    }

    public Integer getLevel() {
        return level;
    }

    public Integer getAwardPoints() {
        return awardPoints;
    }
}
