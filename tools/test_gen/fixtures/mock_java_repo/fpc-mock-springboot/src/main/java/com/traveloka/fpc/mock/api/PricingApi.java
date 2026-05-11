package com.traveloka.fpc.mock.api;

import org.springframework.web.bind.annotation.*;

@RequestMapping("/api/pricing")
public interface PricingApi {

    @PostMapping("/calculate")
    PricingResponse calculatePrice(@RequestBody PricingRequest request);

    @PostMapping("/campaign/apply")
    CampaignResponse applyCampaign(@RequestBody CampaignRequest request);

    @GetMapping("/rules")
    RulesResponse getRules(@RequestParam String currency);

    @DeleteMapping("/cache/{key}")
    void clearCache(@PathVariable String key);
}
