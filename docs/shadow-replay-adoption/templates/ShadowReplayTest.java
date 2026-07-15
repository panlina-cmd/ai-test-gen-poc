import com.intuit.karate.Results;
import com.intuit.karate.junit5.Karate;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;

/**
 * Dedicated runner for shadow replay.
 *
 * This runner is opt-in only. Ordinary service-test and deployment workflows
 * must not run shadow replay implicitly via broad `./gradlew test` commands.
 */
class ShadowReplayTest {

  @Test
  void runShadowReplay() {
    if (!"true".equalsIgnoreCase(System.getenv("SHADOW_REPLAY_ENABLED"))) {
      return;
    }

    int threads = parseThreads(System.getenv("SHADOW_REPLAY_THREADS"));

    Results results = new Karate()
        .path("classpath:<service>/shadowReplay")
        .tags("@shadowReplay")
        .reportDir("build/shadow-replay-reports")
        .backupReportDir(false)
        .parallel(threads);

    if ("true".equalsIgnoreCase(System.getenv("SHADOW_FAIL_ON_DIFF"))) {
      assertEquals(0, results.getFailCount(), results.getErrorMessages());
    }
  }

  private int parseThreads(String value) {
    if (value == null || value.isBlank()) {
      return 10;
    }
    try {
      return Integer.parseInt(value);
    } catch (NumberFormatException ignored) {
      return 10;
    }
  }
}
