package com.cloudland.util;

import com.cloudland.mapper.LandMapper;
import com.cloudland.mapper.Order2Mapper;
import com.cloudland.mapper.ProductMapper;
import com.cloudland.pojo.Land;
import com.cloudland.pojo.Order2;
import com.cloudland.pojo.Product;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.InjectMocks;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import java.util.Arrays;
import java.util.Collections;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * 超时未支付订单清理（OrderClear）的单元测试。
 *
 * <p>为什么值得单独测：它是 {@code @Scheduled} 任务，线上没有返回值、没人点按钮，
 * 出错的唯一表现是"库存莫名其妙少了/土地一直锁着"。而它又最容易踩孤儿数据：
 * 产品被后台删掉后，{@code selectById} 返回 null，旧代码直接 setter → NPE，
 * 整轮事务回滚，后面所有超时订单都清不掉。
 *
 * <p>这里用 Mockito 替换三个 Mapper，不连数据库；真实 SQL 与事务交由接口层验证。
 */
@ExtendWith(MockitoExtension.class)
class OrderClearTest {

    @Mock
    private Order2Mapper order2Mapper;
    @Mock
    private LandMapper landMapper;
    @Mock
    private ProductMapper productMapper;

    @InjectMocks
    private OrderClear orderClear;

    private Order2 order(Integer id, Integer pId, Integer num, Integer status) {
        Order2 order = new Order2();
        order.setId(id);
        order.setPId(pId);
        order.setNum(num);
        order.setStatus(status);
        return order;
    }

    private Product product(Integer id, Double num) {
        Product product = new Product();
        product.setId(id);
        product.setNum(num);
        return product;
    }

    @Test
    @DisplayName("未支付产品订单：库存回补后物理删单")
    void unpaidProductOrderRestoresStockAndDeletes() {
        Order2 unpaid = order(1, 20, 2, 0);
        when(order2Mapper.selectList(null)).thenReturn(Collections.singletonList(unpaid));
        when(productMapper.selectById(20)).thenReturn(product(20, 5.0));

        orderClear.executeTask();

        ArgumentCaptor<Product> captor = ArgumentCaptor.forClass(Product.class);
        verify(productMapper).updateById(captor.capture());
        assertThat(captor.getValue().getNum()).isEqualTo(7.0);
        verify(order2Mapper).deleteById(unpaid);
    }

    @Test
    @DisplayName("未支付土地订单：土地释放为可租后物理删单")
    void unpaidLandOrderReleasesLandAndDeletes() {
        Order2 unpaid = order(2, 10, -1, 0);
        when(order2Mapper.selectList(null)).thenReturn(Collections.singletonList(unpaid));

        orderClear.executeTask();

        ArgumentCaptor<Land> captor = ArgumentCaptor.forClass(Land.class);
        verify(landMapper).updateById(captor.capture());
        assertThat(captor.getValue().getStatus()).isEqualTo(1);
        verify(order2Mapper).deleteById(unpaid);
    }

    @Test
    @DisplayName("产品已删除的孤儿订单：跳过回补但仍删单，不能 NPE 拖垮整轮清理")
    void orphanProductOrderIsDeletedWithoutNpe() {
        Order2 orphan = order(3, 999, 1, 0);
        when(order2Mapper.selectList(null)).thenReturn(Collections.singletonList(orphan));
        when(productMapper.selectById(999)).thenReturn(null);

        orderClear.executeTask();

        verify(productMapper, never()).updateById(any());
        verify(order2Mapper).deleteById(orphan);
    }

    @Test
    @DisplayName("已支付订单不参与清理")
    void paidOrdersAreUntouched() {
        when(order2Mapper.selectList(null))
                .thenReturn(Arrays.asList(order(4, 20, 1, 1), order(5, 10, -1, 1)));

        orderClear.executeTask();

        verify(productMapper, never()).updateById(any());
        verify(landMapper, never()).updateById(any());
        verify(order2Mapper, never()).deleteById(any());
    }
}
