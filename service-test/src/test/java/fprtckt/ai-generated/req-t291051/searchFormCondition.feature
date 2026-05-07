@fprtckt @ai-generated @req-t291051 @assumed-spec
Feature: [Campaign Support] Search Form Condition — direction-sensitive matching

  # Source: Lark Task t291051 - "[Campaign Support] Search Form Condition Type or Route N sign"
  # AC1: When campaign rule sets searchFormCondition = "CGK-SIN | SIN-CGK RT",
  #      a search of "CGK-SIN | SIN-CGK RT" MUST match (discount applies).
  # AC2: When campaign rule sets searchFormCondition = "CGK-SIN | SIN-CGK RT",
  #      a search of "SIN-CGK | CGK-SIN RT" MUST NOT match — direction-sensitive
  #      (this is the regression the requirement is fixing).
  # AC3: One-way search MUST NOT match an RT-only rule.
  #
  # @assumed-spec: API path & schema below are placeholders. Replace once
  # PRD https://traveloka.sg.larksuite.com/wiki/JTCCw2Mo9iuIDwkZDTFl6rWhglf
  # confirms the contract.

  Background:
    * url fprtckt.host
    * path '/api/campaign/match'

  @positive
  Scenario: AC1 — Matching RT search direction triggers the discount
    * def request = read('data/request_searchform_match.json')
    Given request request
    When method POST
    Then status 200
    And match response.matched == true
    And match response.matchedBy == 'searchFormCondition'
    And match response.appliedDiscount > 0

  @negative @direction
  Scenario: AC2 — Reversed-direction RT search does NOT match (regression fix)
    * def request = read('data/request_searchform_reversed.json')
    Given request request
    When method POST
    Then status 200
    And match response.matched == false
    And match response.matchReason == 'directionMismatch'
    And match response.appliedDiscount == null

  @negative @triptype
  Scenario: AC3 — One-way search does NOT match an RT-only campaign
    * def request = read('data/request_searchform_oneway.json')
    Given request request
    When method POST
    Then status 200
    And match response.matched == false
    And match response.matchReason == 'tripTypeMismatch'
