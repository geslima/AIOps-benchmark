package lab.airline.domain;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;

@Entity
@Table(name = "aircraft")
public class Aircraft {

    @Id
    @Column(name = "code")
    private String code;

    @Column(name = "model")
    private String model;

    protected Aircraft() {
    }

    public String getCode() {
        return code;
    }

    public String getModel() {
        return model;
    }
}
