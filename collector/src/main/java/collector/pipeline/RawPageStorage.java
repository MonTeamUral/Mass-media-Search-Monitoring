package collector.pipeline;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import software.amazon.awssdk.auth.credentials.AwsBasicCredentials;
import software.amazon.awssdk.auth.credentials.StaticCredentialsProvider;
import software.amazon.awssdk.core.checksums.RequestChecksumCalculation;
import software.amazon.awssdk.core.checksums.ResponseChecksumValidation;
import software.amazon.awssdk.core.sync.RequestBody;
import software.amazon.awssdk.http.urlconnection.UrlConnectionHttpClient;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.s3.S3Client;
import software.amazon.awssdk.services.s3.model.GetObjectRequest;
import software.amazon.awssdk.services.s3.model.PutObjectRequest;

import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.LocalDate;
import java.util.HexFormat;

/** Исходные страницы статей в Garage (S3). Ключ записывается в news.raw_key. */
@Component
public class RawPageStorage {
    private static final Logger log = LoggerFactory.getLogger(RawPageStorage.class);

    private final S3Client s3;
    private final String bucket;

    public RawPageStorage(@Value("${s3.endpoint:}") String endpoint,
                          @Value("${s3.region:garage}") String region,
                          @Value("${s3.bucket:raw-pages}") String bucket,
                          @Value("${s3.access-key-id:}") String accessKeyId,
                          @Value("${s3.secret-access-key:}") String secretAccessKey) {
        this.bucket = bucket;
        if (endpoint.isBlank() || accessKeyId.isBlank()) {
            log.warn("S3 не настроен (S3_ENDPOINT, S3_ACCESS_KEY_ID): исходные страницы не сохраняются");
            this.s3 = null;
            return;
        }
        this.s3 = S3Client.builder()
                .endpointOverride(URI.create(endpoint))
                .region(Region.of(region))
                .credentialsProvider(StaticCredentialsProvider.create(
                        AwsBasicCredentials.create(accessKeyId, secretAccessKey)))
                // Garage понимает только адреса вида http://garage:3900/бакет/ключ
                .forcePathStyle(true)
                // контрольные суммы нового формата Garage не понимает (Invalid payload signature)
                .requestChecksumCalculation(RequestChecksumCalculation.WHEN_REQUIRED)
                .responseChecksumValidation(ResponseChecksumValidation.WHEN_REQUIRED)
                .httpClient(UrlConnectionHttpClient.create())
                .build();
    }

    /** Возвращает ключ сохранённой страницы или null, если сохранить не вышло. */
    public String save(long sourceId, String url, String html) {
        if (s3 == null) return null;
        LocalDate today = LocalDate.now();
        String key = "%d/%d/%02d/%02d/%s.html".formatted(
                sourceId, today.getYear(), today.getMonthValue(), today.getDayOfMonth(), sha1(url));
        try {
            s3.putObject(PutObjectRequest.builder()
                            .bucket(bucket)
                            .key(key)
                            .contentType("text/html; charset=utf-8")
                            .build(),
                    RequestBody.fromString(html, StandardCharsets.UTF_8));
            return key;
        } catch (RuntimeException ex) {
            // статья важнее копии страницы: сохраняем её и без raw_key
            log.warn("Не удалось сохранить страницу {} в S3: {}", url, ex.toString());
            return null;
        }
    }

    /** Сохраненная страница по ключу из news.raw_key. */
    public String load(String key) {
        if (s3 == null) throw new IllegalStateException("S3 не настроен: сохраненные страницы недоступны");
        return s3.getObjectAsBytes(GetObjectRequest.builder().bucket(bucket).key(key).build()).asUtf8String();
    }

    private static String sha1(String value) {
        try {
            return HexFormat.of().formatHex(
                    MessageDigest.getInstance("SHA-1").digest(value.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException(ex);
        }
    }
}
