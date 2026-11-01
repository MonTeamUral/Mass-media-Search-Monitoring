package collector.entity;

import jakarta.persistence.*;

@Entity
@Table(name = "news_sources")
public class NewsSource {
    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(nullable = false)
    private String name;

    @Column(nullable = false, unique = true)
    private String url;

    protected NewsSource() { }

    public NewsSource(String name, String url) {
        this.name = name;
        this.url = url;
    }

    public Long getId() { return id; }
    public String getName() { return name; }
    public String getUrl() { return url; }
}
