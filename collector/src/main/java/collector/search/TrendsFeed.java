package collector.search;

import org.jsoup.Jsoup;
import org.jsoup.nodes.Document;
import org.jsoup.nodes.Element;
import org.jsoup.parser.Parser;

import java.time.OffsetDateTime;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Лента Google Trends «Daily Search Trends» (RSS): последние взлетевшие запросы страны или региона.
 * У запроса – примерное число поисков («2000+»), когда он взлетел и новости, которыми Google объясняет всплеск.
 */
public final class TrendsFeed {
    /** Новость, которой Google объясняет всплеск запроса. */
    public record News(String title, String url, String source) { }

    public record Trend(String query, long traffic, OffsetDateTime startedAt, List<News> news) { }

    // новостей у запроса бывает до десятка, для пояснения хватает первых
    static final int MAX_NEWS = 3;
    private static final Pattern TRAFFIC = Pattern.compile("(\\d[\\d\\s,]*)\\s*([KkMmКкМм]?)");
    private static final int MAX_QUERY_CHARS = 200;

    private TrendsFeed() { }

    public static List<Trend> parse(String xml) {
        Document doc = Jsoup.parse(xml, "", Parser.xmlParser());
        List<Trend> trends = new ArrayList<>();
        for (Element item : doc.select("item")) {
            String query = normalize(text(item, "title"));
            if (query.isEmpty()) continue;
            List<News> news = new ArrayList<>();
            for (Element element : item.select("ht|news_item")) {
                String title = text(element, "ht|news_item_title");
                String url = text(element, "ht|news_item_url");
                if (title.isEmpty() || !url.startsWith("http")) continue;
                news.add(new News(title, url, text(element, "ht|news_item_source")));
                if (news.size() == MAX_NEWS) break;
            }
            trends.add(new Trend(query, traffic(text(item, "ht|approx_traffic")), date(text(item, "pubDate")),
                    List.copyOf(news)));
        }
        return trends;
    }

    /**
     * Запрос в одном виде для всех источников: строчные буквы, ё как е, без знаков препинания (кроме точки
     * и дефиса внутри слов), одиночные пробелы. Так «Енисей – Динамо» и «енисей динамо» – один запрос.
     */
    public static String normalize(String query) {
        if (query == null) return "";
        String text = query.toLowerCase(Locale.forLanguageTag("ru")).replace('ё', 'е')
                .replaceAll("[^\\p{L}\\p{N}.\\-]+", " ")
                // точки и дефисы, которые стоят отдельно, а не внутри слова
                .replaceAll("(?<=^|\\s)[.\\-]+|[.\\-]+(?=\\s|$)", " ")
                .replaceAll("\\s+", " ")
                .trim();
        return text.length() > MAX_QUERY_CHARS ? text.substring(0, MAX_QUERY_CHARS).trim() : text;
    }

    /** «2000+» – 2000, «10K+» – 10000; без числа – 0. */
    static long traffic(String raw) {
        Matcher matcher = TRAFFIC.matcher(raw == null ? "" : raw);
        if (!matcher.find()) return 0;
        long value = Long.parseLong(matcher.group(1).replaceAll("[\\s,]", ""));
        return switch (matcher.group(2).toLowerCase(Locale.ROOT)) {
            case "k", "к" -> value * 1_000;
            case "m", "м" -> value * 1_000_000;
            default -> value;
        };
    }

    static OffsetDateTime date(String raw) {
        try {
            return raw.isEmpty() ? null : OffsetDateTime.parse(raw, DateTimeFormatter.RFC_1123_DATE_TIME);
        } catch (DateTimeParseException ex) {
            return null;
        }
    }

    private static String text(Element parent, String selector) {
        Element element = parent.selectFirst(selector);
        return element == null ? "" : element.text().trim();
    }
}
