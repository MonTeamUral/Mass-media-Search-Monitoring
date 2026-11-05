package collector.entity;

import jakarta.persistence.*;

import java.util.List;

/** Источник из общей таблицы sources. Список ведёт тимлид миграциями, collector только читает. */
@Entity
@Table(name = "sources")
public class NewsSource {
    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(nullable = false, columnDefinition = "text")
    private String name;

    /** rss, html или telegram: по нему выбирается парсер. */
    @Column(nullable = false, columnDefinition = "text")
    private String kind;

    @Column(nullable = false, unique = true, columnDefinition = "text")
    private String url;

    @Column(nullable = false)
    private boolean enabled;

    /** Рубрики, которые нужны из этого источника. Пустой список: все статьи. */
    @Column(nullable = false, columnDefinition = "text[]")
    private String[] categories = new String[0];

    protected NewsSource() { }

    public Long getId() { return id; }
    public String getName() { return name; }
    public String getKind() { return kind; }
    public String getUrl() { return url; }
    public boolean isEnabled() { return enabled; }
    public List<String> getCategories() { return List.of(categories); }
}
