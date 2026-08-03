Feature: Shadow Replay HTTP Client

  Scenario:
    * url targetUrl
    * path targetPath
    * headers headers
    * request payload
    * method method
    # HTTP responses, including 4xx/5xx, are comparison inputs. `callSafe` in
    # shadow-replay.feature marks only transport/feature failures as unavailable.
    * def failed = false
    * def responseBody = response
