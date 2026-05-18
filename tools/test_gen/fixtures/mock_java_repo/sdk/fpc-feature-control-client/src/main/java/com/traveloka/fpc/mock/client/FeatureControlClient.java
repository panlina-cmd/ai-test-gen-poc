package com.traveloka.fpc.mock.client;

import org.springframework.cloud.openfeign.FeignClient;

@FeignClient(
    name = FeatureControlClient.FEIGN_NAME,
    url = "${feature-control.url}"
)
public interface FeatureControlClient {
    String FEIGN_NAME = "featureControlClient";

    double getThreshold(String key);
}
