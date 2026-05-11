Feature: Reusable scenarios for pricing

  Background:
    * url fprtckt.host

  @ignore @scenarioName=assertCalculateSuccess
  Scenario: Assert calculate returns 200
    Given path '/api/pricing/calculate'
    And request __arg.request_json
    When method POST
    Then status 200
