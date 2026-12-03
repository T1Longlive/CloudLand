package com.cloudland.util;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.cloudland.mapper.LandMapper;
import com.cloudland.mapper.Order2Mapper;
import com.cloudland.mapper.ProductMapper;
import com.cloudland.pojo.Land;
import com.cloudland.pojo.Order2;
import com.cloudland.pojo.Product;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import javax.annotation.Resource;
import java.util.List;

@Component
public class OrderClear {
    @Resource
    private Order2Mapper order2Mapper;
    @Resource
    private LandMapper landMapper;
    @Resource
    private ProductMapper productMapper;

    @Scheduled(cron = "0 0 0 * * ?")
    @Transactional(rollbackFor = Exception.class)
    public void executeTask() {
        List<Order2> order2s = order2Mapper.selectList(null);
        for (Order2 order : order2s) {
            if (!Integer.valueOf(0).equals(order.getStatus())) {
                continue;
            }
            if (Integer.valueOf(-1).equals(order.getNum())) {
                // 条件释放：只有仍处于「已锁定(0)」才置回可租，避免和手动删单/新租地并发时误释放
                landMapper.update(null, Wrappers.<Land>update()
                        .eq("id", order.getPId())
                        .eq("status", 0)
                        .set("status", 1));
            } else if (order.getNum() != null && order.getNum() > 0) {
                // 原子回补：num = num + n。产品已删除时 affected rows = 0，跳过即可。
                productMapper.update(null, Wrappers.<Product>update()
                        .eq("id", order.getPId())
                        .setSql("num = num + " + order.getNum()));
            }
            order2Mapper.deleteById(order);
        }
    }
}
