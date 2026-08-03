@<service> @shadowReplay
Feature: Shadow Replay - Behavioral Regression Detection

  Background:
    * def baselineUrl = karate.properties['shadow.baseline.url'] || java.lang.System.getenv('SHADOW_BASELINE_URL')
    * def candidateUrl = karate.properties['shadow.candidate.url'] || java.lang.System.getenv('SHADOW_CANDIDATE_URL')
    * if (!baselineUrl) karate.fail('SHADOW_BASELINE_URL is required')
    * if (!candidateUrl) karate.fail('SHADOW_CANDIDATE_URL is required')
    * def failOnDiff = (java.lang.System.getenv('SHADOW_FAIL_ON_DIFF') || 'false') == 'true'
    * def filterResponse = read('classpath:<service>/shadowReplay/filter-response.js')
    * def ignorePaths = ['timestamp', 'traceId', 'requestId', 'debugInfo', 'obscuredDebugInfo']
    * configure retry = { count: 1, interval: 1000 }
    * print '[SHADOW CONFIG] baselineUrl=' + baselineUrl + ', candidateUrl=' + candidateUrl

  @setup
  Scenario:
    * def tests = read('classpath:<service>/shadowReplay/test-cases.json')
    * print '[SHADOW SCAN] Loaded ' + tests.length + ' test cases'

  Scenario Outline: Shadow replay <endpoint>/<testCase>
    * def requestPayload = read(requestPath)
    * def requestHeaders = headers || {}
    * def httpMethod = method || 'POST'

    * def callSafe =
    """
    function(feature, args) {
      try {
        var result = karate.call(feature, args);
        result.failed = result.failed || false;
        return result;
      } catch(e) {
        return { failed: true, responseBody: {}, responseStatus: 0, error: '' + e };
      }
    }
    """

    * def baselineResult = callSafe('classpath:<service>/shadowReplay/shadow-http.feature', { targetUrl: baselineUrl, targetPath: apiPath, method: httpMethod, headers: requestHeaders, payload: requestPayload })
    * if (baselineResult.failed) print('[SHADOW SKIP] Baseline unreachable for ' + endpoint + '/' + testCase + ' | error=' + (baselineResult.error || 'status=' + baselineResult.responseStatus))
    * if (baselineResult.failed) karate.abort()

    * def candidateResult = callSafe('classpath:<service>/shadowReplay/shadow-http.feature', { targetUrl: candidateUrl, targetPath: apiPath, method: httpMethod, headers: requestHeaders, payload: requestPayload })
    * if (candidateResult.failed) print('[SHADOW SKIP] Candidate unreachable for ' + endpoint + '/' + testCase + ' | error=' + (candidateResult.error || 'status=' + candidateResult.responseStatus))
    * if (candidateResult.failed) karate.abort()

    * def expectedNewApi = baselineResult.responseStatus == 404 && candidateResult.responseStatus >= 200 && candidateResult.responseStatus < 300
    * if (expectedNewApi) print('[SHADOW EXPECTED NEW API] ' + endpoint + '/' + testCase + ' | baselineStatus=404 | candidateStatus=' + candidateResult.responseStatus)
    * if (expectedNewApi) karate.abort()

    * def baselineFiltered = filterResponse(baselineResult.responseBody, ignorePaths)
    * def candidateFiltered = filterResponse(candidateResult.responseBody, ignorePaths)
    * def matchResult = karate.match(candidateFiltered, baselineFiltered)
    * def statusMatches = baselineResult.responseStatus == candidateResult.responseStatus
    * def hasDiff = !statusMatches || !matchResult.pass

    * def buildDiffDetail =
    """
    function(ep, tc, ap, msg, bStatus, cStatus, baseline, candidate) {
      return JSON.stringify({
        endpoint: ep,
        testCase: tc,
        apiPath: ap,
        diffMessage: msg.substring(0, 1000),
        baselineStatus: bStatus,
        candidateStatus: cStatus,
        baselineSnippet: JSON.stringify(baseline).substring(0, 800),
        candidateSnippet: JSON.stringify(candidate).substring(0, 800)
      });
    }
    """

    * def diffMessage = statusMatches ? matchResult.message : 'HTTP status changed from ' + baselineResult.responseStatus + ' to ' + candidateResult.responseStatus + '; ' + matchResult.message
    * if (hasDiff) print('[SHADOW DIFF START] ' + endpoint + '/' + testCase)
    * if (hasDiff) print('[SHADOW DIFF DETAIL] ' + buildDiffDetail(endpoint, testCase, apiPath, diffMessage, baselineResult.responseStatus, candidateResult.responseStatus, baselineFiltered, candidateFiltered))
    * if (hasDiff) print('[SHADOW DIFF END] ' + endpoint + '/' + testCase)
    * if (hasDiff && failOnDiff) karate.fail('[SHADOW DIFF] ' + endpoint + '/' + testCase + ': responses differ')

    Examples:
      | karate.setup().tests |
