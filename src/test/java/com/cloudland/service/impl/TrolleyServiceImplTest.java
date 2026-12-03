package com.cloudland.service.impl;

import com.cloudland.Interceptor.MyInterceptor;
import com.cloudland.controller.result.Code;
import com.cloudland.controller.result.Result;
import com.cloudland.mapper.CloudLandFileMapper;
import com.cloudland.mapper.LandMapper;
import com.cloudland.mapper.ProductMapper;
import com.cloudland.mapper.TrolleyMapper;
import com.cloudland.pojo.CloudLandFile;
import com.cloudland.pojo.Land;
import com.cloudland.pojo.Product;
import com.cloudland.pojo.Trolley;
import com.cloudland.pojo.User;
import com.cloudland.pojo.vo.LandVO;
import com.cloudland.pojo.vo.TrolleyVo;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.InjectMocks;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import javax.servlet.http.HttpServletRequest;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * 购物车服务：VO 组装（土地/产品两条分支）与归属校验。
 *
 * <p>购物车是下单的前置入口，这里错了会表现成「加购成功但结算页 500」，
 * 所以两条分支都要钉住。
 */
@ExtendWith(MockitoExtension.class)
class TrolleyServiceImplTest {

    @Mock
    private TrolleyMapper trolleyMapper;
    @Mock
    private LandMapper landMapper;
    @Mock
    private ProductMapper productMapper;
    @Mock
    private CloudLandFileMapper cloudLandFileMapper;
    @Mock
    private HttpServletRequest request;

    @InjectMocks
    private TrolleyServiceImpl trolleyService;

    @BeforeEach
    void injectBaseMapper() {
        // ServiceImpl 的 baseMapper 是父类字段，@InjectMocks 不会自动注入，手动塞进去
        org.springframework.test.util.ReflectionTestUtils.setField(
                trolleyService, "baseMapper", trolleyMapper);
    }

    private void loginAs(Integer uid, Integer power) {
        when(request.getAttribute(MyInterceptor.ATTR_USER_ID)).thenReturn(uid);
        when(request.getAttribute(MyInterceptor.ATTR_USER_POWER)).thenReturn(power);
    }

    private Trolley trolley(Integer id, Integer pId, Integer num, Integer uId) {
        return new Trolley().setId(id).setPId(pId).setNum(num).setUId(uId);
    }

    @Test
    @DisplayName("购物车产品条目：组装价格/名称/图片/库存/状态")
    @SuppressWarnings("unchecked")
    void selectProductTrolleyAssemblesVo() {
        when(trolleyMapper.selectList(any())).thenReturn(Collections.singletonList(trolley(1, 20, 2, 5)));
        Product product = new Product();
        product.setId(20);
        product.setPrice(10.5);
        product.setProductName("产品A");
        product.setImg("p.jpg");
        product.setNum(8.0);
        product.setStatus(1);
        when(productMapper.selectById(20)).thenReturn(product);

        Result result = trolleyService.selectTrolley(new User().setId(5));

        assertThat(result.getCode()).isEqualTo(Code.SELECT_OK);
        List<TrolleyVo> vos = (List<TrolleyVo>) result.getData();
        assertThat(vos).hasSize(1);
        assertThat(vos.get(0).getProductName()).isEqualTo("产品A");
        assertThat(vos.get(0).getPrice()).isEqualTo(10.5);
        assertThat(vos.get(0).getImg()).isEqualTo("p.jpg");
        assertThat(vos.get(0).getStatus()).isEqualTo(1);
    }

    @Test
    @DisplayName("购物车土地条目：图片路径加 Land_{id} 前缀")
    @SuppressWarnings("unchecked")
    void selectLandTrolleyPrefixesImagePath() {
        when(trolleyMapper.selectList(any())).thenReturn(Collections.singletonList(trolley(2, 10, -1, 5)));
        LandVO land = new LandVO();
        land.setId(10);
        land.setLandName("地块A");
        land.setPrice(100.0);
        land.setStatus(1);
        when(landMapper.selectById(10)).thenReturn(land);

        CloudLandFile image = new CloudLandFile();
        image.setPath("a.jpg");
        when(cloudLandFileMapper.selectList(any()))
                .thenReturn(new ArrayList<>(Collections.singletonList(image)));

        Result result = trolleyService.selectTrolley(new User().setId(5));

        List<TrolleyVo> vos = (List<TrolleyVo>) result.getData();
        assertThat(vos.get(0).getProductName()).isEqualTo("地块A");
        assertThat(vos.get(0).getImg()).isEqualTo("Land_10/Images/a.jpg");
    }

    @Test
    @DisplayName("删除购物车：非本人且非员工返回 POWER_ERR，且不执行删除")
    void customerCannotDeleteOthersTrolley() {
        loginAs(5, 0);
        when(trolleyMapper.selectById(1)).thenReturn(trolley(1, 20, 2, 6));

        Result result = trolleyService.deleteTrolley(1);

        assertThat(result.getCode()).isEqualTo(Code.POWER_ERR);
        verify(trolleyMapper, never()).deleteById(any());
    }

    @Test
    @DisplayName("删除购物车：员工可删任意条目")
    void staffCanDeleteAnyTrolley() {
        loginAs(1, 1);
        when(trolleyMapper.selectById(1)).thenReturn(trolley(1, 20, 2, 6));

        Result result = trolleyService.deleteTrolley(1);

        assertThat(result.getCode()).isEqualTo(Code.DELETE_OK);
        verify(trolleyMapper).deleteById(1);
    }

    @Test
    @DisplayName("删除不存在的购物车条目：幂等成功")
    void deletingMissingTrolleyIsIdempotent() {
        when(trolleyMapper.selectById(99)).thenReturn(null);

        Result result = trolleyService.deleteTrolley(99);

        assertThat(result.getCode()).isEqualTo(Code.DELETE_OK);
        verify(trolleyMapper).deleteById(99);
    }

    @Test
    @DisplayName("加购：归属强制改成当前登录用户，忽略客户端传入的 uId")
    void addTrolleyForcesCurrentUser() {
        when(request.getAttribute(MyInterceptor.ATTR_USER_ID)).thenReturn(5);
        when(productMapper.selectById(20)).thenReturn(new Product().setId(20));
        Trolley input = trolley(null, 20, 2, 999);

        Result result = trolleyService.addTrolley(input);

        assertThat(result.getCode()).isEqualTo(Code.ADD_OK);
        assertThat(input.getUId()).isEqualTo(5);
        verify(trolleyMapper).insert(input);
    }

    @Test
    @DisplayName("加购：pId/num 缺失或商品不存在时拒绝，不写脏行")
    void invalidTrolleyIsRejected() {
        when(request.getAttribute(MyInterceptor.ATTR_USER_ID)).thenReturn(5);
        assertThat(trolleyService.addTrolley(trolley(null, 20, null, 5)).getCode())
                .isEqualTo(Code.ADD_ERR);

        when(landMapper.selectById(10)).thenReturn(null);
        assertThat(trolleyService.addTrolley(trolley(null, 10, -1, 5)).getCode())
                .isEqualTo(Code.ADD_ERR);

        when(productMapper.selectById(20)).thenReturn(null);
        assertThat(trolleyService.addTrolley(trolley(null, 20, 2, 5)).getCode())
                .isEqualTo(Code.ADD_ERR);

        verify(trolleyMapper, never()).insert(any());
    }

    @Test
    @DisplayName("加购土地：土地存在时允许写入")
    void addLandTrolleySucceedsWhenLandExists() {
        when(request.getAttribute(MyInterceptor.ATTR_USER_ID)).thenReturn(5);
        LandVO land = new LandVO();
        land.setId(10);
        when(landMapper.selectById(10)).thenReturn(land);

        Result result = trolleyService.addTrolley(trolley(null, 10, -1, 5));

        assertThat(result.getCode()).isEqualTo(Code.ADD_OK);
        verify(trolleyMapper).insert(any(Trolley.class));
    }
}
