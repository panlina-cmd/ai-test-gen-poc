Feature: Shadow Replay HTTP Client

  Scenario:
    * url targetUrl
    * path targetPath
    * headers headers
    * request payload
    * method method
    * def failed = responseStatus < 200 || responseStatus >= 500
    * def responseBody = response
