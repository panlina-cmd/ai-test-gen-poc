package com.traveloka.fpc.mock.controller;

import org.springframework.web.bind.annotation.RestController;
import org.springframework.beans.factory.annotation.Autowired;

@RestController
public class PricingController implements PricingApi {

    @Autowired
    private PricingService pricingService;

    @Override
    public PricingResponse calculatePrice(PricingRequest request) {
        return pricingService.calculate(request);
    }

    @Override
    public CampaignResponse applyCampaign(CampaignRequest request) {
        return pricingService.applyCampaign(request);
    }
}
