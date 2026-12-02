package com.cloudland.util;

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
            if (order.getStatus() == 0) {
                if (order.getNum() == -1) {
                    Land land = new Land();
                    land.setId(order.getPId());
                    land.setStatus(1);
                    landMapper.updateById(land);
                } else {
                    // 产品已删除的历史订单没有库存可回补；直接跳过回补但要继续删单，
                    // 否则一次 NPE 会让整轮定时清理事务回滚，所有超时订单都清不掉。
                    Product product = productMapper.selectById(order.getPId());
                    if (product != null) {
                        product.setId(order.getPId());
                        product.setNum(product.getNum() + order.getNum());
                        productMapper.updateById(product);
                    }
                }
                order2Mapper.deleteById(order);
            }
        }
    }
}
