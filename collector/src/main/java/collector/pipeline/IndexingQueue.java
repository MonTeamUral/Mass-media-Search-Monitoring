package collector.pipeline;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.amqp.AmqpException;
import org.springframework.amqp.core.MessageBuilder;
import org.springframework.amqp.core.MessageDeliveryMode;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.stereotype.Component;

import java.nio.charset.StandardCharsets;

/** Ставит задачу ai-worker в очередь news_indexing: {"news_id": 12345}. */
@Component
public class IndexingQueue {
    private static final Logger log = LoggerFactory.getLogger(IndexingQueue.class);
    private static final String QUEUE = "news_indexing";

    private final RabbitTemplate rabbit;

    public IndexingQueue(RabbitTemplate rabbit) {
        this.rabbit = rabbit;
    }

    /** Если очередь недоступна, статья не теряется: ai-worker подберёт её догонялкой. */
    public void publish(long newsId) {
        try {
            byte[] body = ("{\"news_id\": " + newsId + "}").getBytes(StandardCharsets.UTF_8);
            rabbit.send("", QUEUE, MessageBuilder.withBody(body)
                    .setContentType("application/json")
                    .setDeliveryMode(MessageDeliveryMode.PERSISTENT)
                    .build());
        } catch (AmqpException ex) {
            log.warn("Не удалось поставить новость {} в очередь: {}", newsId, ex.toString());
        }
    }
}
