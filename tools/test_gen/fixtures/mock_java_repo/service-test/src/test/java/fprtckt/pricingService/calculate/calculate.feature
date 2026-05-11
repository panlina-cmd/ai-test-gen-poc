Feature: Pricing calculate service test

  Background:
    * url fprtckt.host

  @fprtckt
  Scenario: Calculate price for OW domestic flight
    Given path '/api/pricing/calculate'
    And request read('request_calculate.json')
    When method POST
    Then status 200
    And match response.totalFare > 0

  @fprtckt @negative
  Scenario: Calculate price with invalid currency
    Given path '/api/pricing/calculate'
    And request read('request_invalid_currency.json')
    When method POST
    Then status 400
