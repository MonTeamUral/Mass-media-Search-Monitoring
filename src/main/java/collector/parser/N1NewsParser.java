package collector.parser;

import collector.entity.NewsSource;
import org.jsoup.nodes.Document;
import org.jsoup.nodes.Element;
import org.springframework.stereotype.Component;
import collector.repository.NewsPageRepository;

import java.net.URI;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;
import java.util.stream.Collectors;

/** Один парсер для E1.RU и 74.RU с одинаковой HTML-структурой. */
@Component
public class N1NewsParser extends AbstractNewsParser {
    private static final Set<String> SUPPORTED_HOSTS = Set.of("www.e1.ru", "e1.ru", "74.ru", "www.74.ru");

    public N1NewsParser(NewsPageRepository pageRepository) {
        super(pageRepository);
    }

    @Override
    public boolean supports(NewsSource source) {
        try {
            URI uri = URI.create(source.getUrl());
            return SUPPORTED_HOSTS.contains(uri.getHost()) &&
                    "/text/economics/".equals(uri.getPath());
        } catch (IllegalArgumentException ex) {
            return false;
        }
    }

    @Override
    protected List<String> extractArticleLinks(Document listing, String sourceUrl) {
        String host = URI.create(sourceUrl).getHost();
        LinkedHashSet<String> links = new LinkedHashSet<>();
        for (Element link : listing.select("a[href]")) {
            try {
                URI uri = URI.create(link.absUrl("href"));
                if (host.equalsIgnoreCase(uri.getHost()) &&
                        uri.getPath().matches("/text/economics/\\d{4}/\\d{2}/\\d{2}/\\d+/?")) {
                    links.add(uri.getScheme() + "://" + uri.getAuthority() + uri.getPath());
                }
            } catch (IllegalArgumentException ignored) {
            }
        }
        return List.copyOf(links);
    }

    @Override
    protected String extractTitle(Document article) {
        String title = article.selectFirst("h1") == null ? "" : article.selectFirst("h1").text().trim();
        if (title.isBlank()) title = article.select("meta[property=og:title]").attr("content").trim();
        return title;
    }

    @Override
    protected String extractText(Document article) {
        var blocks = article.select("#articleBody [data-article-block-text]");
        if (blocks.isEmpty()) blocks = article.select("#articleBody div[class*='uiArticleBlockText_']");
        return blocks.stream()
                .map(Element::text)
                .map(String::trim)
                .filter(value -> !value.isBlank())
                .collect(Collectors.joining("\n\n"));
    }
}
