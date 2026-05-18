package com.traveloka.fpc.mock.mapper;

import java.util.List;

public interface PricingRuleMapper {

    List<Object> selectByRoute(String route);

    void insertRule(Object rule);
}
