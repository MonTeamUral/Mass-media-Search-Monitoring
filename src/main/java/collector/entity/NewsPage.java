package collector.entity;

import jakarta.persistence.*;

@Entity
@Table(name = "news_pages")
public class NewsPage {
    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(nullable = false, columnDefinition = "text")
    private String title;

    @Column(nullable = false, columnDefinition = "text")
    private String text;

    @ManyToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "source_id", nullable = false)
    private NewsSource source;

    @Column(nullable = false, unique = true)
    private String url;

    protected NewsPage() { }

    public NewsPage(String title, String text, NewsSource source, String url) {
        this.title = title;
        this.text = text;
        this.source = source;
        this.url = url;
    }

    public Long getId() { return id; }
    public String getTitle() { return title; }
    public String getText() { return text; }
    public NewsSource getSource() { return source; }
    public String getUrl() { return url; }
}
