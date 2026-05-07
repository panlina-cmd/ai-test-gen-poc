@fprtckt @ai-generated @req-t291051 @assumed-spec
Feature: [Campaign Support] Route N sign — per-route subclass matching

  # Source: Lark Task t291051 - "[Campaign Support] Search Form Condition Type or Route N sign"
  # AC4: Route N rule (TripType=RT, Route1=CGK-SIN, Route2=SIN-CGK) matches the
  #      forward-direction search and rejects the reversed one.
  # AC5: Route N rule with per-route subclass restriction (Route1.subclass IN {A,B}
  #      AND Route2.subclass IN {A,B}) requires BOTH legs to satisfy the constraint.
  # AC6: Route N rule MUST NOT leak via "ANY-match": a search where Route1.subclass=C
  #      and Route2.subclass=A MUST NOT match a rule requiring [A,B] on both legs
  #      (this is the high-fare-subclass leakage bug the requirement fixes).
  # AC7: A search whose route count differs from the rule's route count MUST NOT match.

  Background:
    * url fprtckt.host
    * path '/api/campaign/match'

  @positive
  Scenario: AC4a — Forward Route N (CGK-SIN, SIN-CGK) RT matches
    * def request = read('data/request_routen_forward.json')
    Given request request
    When method POST
    Then status 200
    And match response.matched == true
    And match response.matchedBy == 'routeNSign'
    And match response.appliedDiscount > 0

  @negative @direction
  Scenario: AC4b — Reversed Route N order does NOT match
    * def request = read('data/request_routen_reversed.json')
    Given request request
    When method POST
    Then status 200
    And match response.matched == false
    And match response.matchReason == 'directionMismatch'

  @positive
  Scenario: AC5 — Per-route subclass [A,B] on both legs matches when both legs are A
    * def request = read('data/request_routen_subclass_AA.json')
    Given request request
    When method POST
    Then status 200
    And match response.matched == true
    And match response.matchedSubclasses[0] == 'A'
    And match response.matchedSubclasses[1] == 'A'

  @negative @subclass @leakage-regression
  Scenario: AC6 — Mixed subclasses (Route1=C, Route2=A) MUST NOT leak through ANY-match
    * def request = read('data/request_routen_subclass_CA.json')
    Given request request
    When method POST
    Then status 200
    And match response.matched == false
    And match response.matchReason == 'subclassMismatch'
    # Critical: prevents discount being incorrectly applied to high-fare subclasses
    # via the legacy ANY-match logic on combined subclass set {A,B,C,A}.

  @negative @routecount
  Scenario: AC7 — Route count mismatch does NOT match
    * def request = read('data/request_routen_singleleg.json')
    Given request request
    When method POST
    Then status 200
    And match response.matched == false
    And match response.matchReason == 'routeCountMismatch'
