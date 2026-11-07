package collector.search;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.jdbc.core.namedparam.MapSqlParameterSource;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDate;
import java.util.ArrayList;
import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Запись поисковых запросов и их объема в search_queries и search_query_stats (миграция 20261108000001). */
@Repository
public class SearchQueryStore {
    private final NamedParameterJdbcTemplate jdbc;
    private final ObjectMapper json;

    public SearchQueryStore(NamedParameterJdbcTemplate jdbc, ObjectMapper json) {
        this.jdbc = jdbc;
        this.json = json;
    }

    /**
     * Регионы, по которым собирать запросы: выбранные пользователями как «мой регион» и перечисленные
     * в настройке. Код субъекта → код региона в Google Trends; регионы без данных у Google пропускаются.
     */
    public Map<String, String> trendsRegions(Collection<String> configured) {
        List<String> codes = new ArrayList<>(configured);
        // пустой список в IN () – ошибка SQL
        codes.add("");
        Map<String, String> regions = new LinkedHashMap<>();
        jdbc.query("""
                SELECT code, trends_geo FROM regions
                WHERE trends_geo IS NOT NULL
                  AND (code IN (:codes) OR code IN (SELECT region_code FROM user_config WHERE region_code IS NOT NULL))
                ORDER BY code""",
                Map.of("codes", codes),
                row -> { regions.put(row.getString("code"), row.getString("trends_geo")); });
        return regions;
    }

    /**
     * Запрос и его объем за день. Если запрос уже есть, обновляются время, когда его видели последний раз,
     * и новости-пояснения; объем за день берется наибольший из собранных.
     *
     * @param regionCode код субъекта; null – вся Россия
     * @return true, если запрос новый
     */
    @Transactional
    public boolean save(String provider, String regionCode, TrendsFeed.Trend trend, LocalDate day) {
        MapSqlParameterSource query = new MapSqlParameterSource()
                .addValue("text", trend.query())
                .addValue("context", context(trend.news()));
        Map<String, Object> row = jdbc.queryForMap("""
                INSERT INTO search_queries (text, context) VALUES (:text, CAST(:context AS jsonb))
                ON CONFLICT (text) DO UPDATE SET
                    last_seen_at = now(),
                    context = CASE WHEN jsonb_array_length(EXCLUDED.context) > 0
                                   THEN EXCLUDED.context ELSE search_queries.context END
                RETURNING id, (xmax = 0) AS inserted""", query);

        jdbc.update("""
                INSERT INTO search_query_stats (query_id, provider, region_code, period, day, traffic, started_at)
                VALUES (:id, :provider, :region, 'day', :day, :traffic, :started)
                ON CONFLICT (query_id, provider, region_code, period, day) DO UPDATE SET
                    traffic = GREATEST(search_query_stats.traffic, EXCLUDED.traffic),
                    started_at = LEAST(search_query_stats.started_at, EXCLUDED.started_at),
                    collected_at = now()""",
                new MapSqlParameterSource()
                        .addValue("id", row.get("id"))
                        .addValue("provider", provider)
                        .addValue("region", regionCode)
                        .addValue("day", day)
                        .addValue("traffic", trend.traffic())
                        .addValue("started", trend.startedAt()));
        return Boolean.TRUE.equals(row.get("inserted"));
    }

    private String context(List<TrendsFeed.News> news) {
        try {
            return json.writeValueAsString(news);
        } catch (JsonProcessingException ex) {
            return "[]";
        }
    }
}
