package com.traveloka.fpc.mock.service;

import com.traveloka.fpc.mock.api.PricingResponse;
import com.traveloka.fpc.mock.api.PricingRequest;
import com.traveloka.fpc.mock.client.FeatureControlClient;
import com.traveloka.fpc.mock.mapper.PricingRuleMapper;

public class PricingServiceImpl implements PricingService {

    private final FeatureControlClient featureControlClient;
    private final PricingRuleMapper pricingRuleMapper;

    public PricingServiceImpl(
        FeatureControlClient featureControlClient,
        PricingRuleMapper pricingRuleMapper
    ) {
        this.featureControlClient = featureControlClient;
        this.pricingRuleMapper = pricingRuleMapper;
    }

    @Override
    public PricingResponse calculate(PricingRequest request) {
        double threshold = featureControlClient.getThreshold("bundling.safeguard.threshold");
        if (threshold > 0) {
            return new PricingResponse(threshold);
        }
        return new PricingResponse(0);
    }

    @Override
    public Object applyCampaign(Object request) {
        return pricingRuleMapper.selectByRoute("CGK-SIN");
    }
}
