package com.traveloka.fpc.mock.service;

import com.traveloka.fpc.mock.api.PricingResponse;
import com.traveloka.fpc.mock.api.PricingRequest;

public interface PricingService {

    PricingResponse calculate(PricingRequest request);

    Object applyCampaign(Object request);
}
