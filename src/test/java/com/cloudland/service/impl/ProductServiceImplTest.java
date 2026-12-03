package com.cloudland.service.impl;

import com.baomidou.mybatisplus.extension.plugins.pagination.Page;
import com.cloudland.config.StorageProperties;
import com.cloudland.controller.result.Code;
import com.cloudland.controller.result.Result;
import com.cloudland.mapper.ProductMapper;
import com.cloudland.pojo.Product;
import com.cloudland.pojo.vo.ProductVO;
import com.cloudland.util.FileUtil;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.InjectMocks;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.web.multipart.MultipartFile;

import java.io.File;
import java.util.ArrayList;
import java.util.Collections;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * 产品服务的图片文件生命周期与分页委托测试。
 */
@ExtendWith(MockitoExtension.class)
class ProductServiceImplTest {

    @Mock
    private FileUtil fileUtil;
    @Mock
    private ProductMapper productMapper;
    @Mock
    private StorageProperties storageProperties;

    @InjectMocks
    private ProductServiceImpl productService;

    @Test
    @DisplayName("新增产品：图片路径来自文件工具，然后落库")
    void saveProductStoresImagePath() {
        MultipartFile image = mock(MultipartFile.class);
        when(fileUtil.defineDirectory(any(), any(), any(), any(), any()))
                .thenReturn(Collections.singletonList("p.jpg"));
        Product product = new Product();

        Result result = productService.save(image, product);

        assertThat(result.getCode()).isEqualTo(Code.ADD_OK);
        ArgumentCaptor<Product> captor = ArgumentCaptor.forClass(Product.class);
        verify(productMapper).insert(captor.capture());
        assertThat(captor.getValue().getImg()).isEqualTo("p.jpg");
    }

    @Test
    @DisplayName("删除产品：先删图片目录，再批量删库")
    void deleteProductRemovesImageFolder() {
        Product product = new Product();
        product.setId(1);
        product.setImg("p.jpg");
        when(productMapper.selectById(1)).thenReturn(product);
        when(storageProperties.getProductPath("p.jpg")).thenReturn("/tmp/p.jpg");

        Result result = productService.delete(new Integer[]{1});

        assertThat(result.getCode()).isEqualTo(Code.DELETE_OK);
        verify(fileUtil).deleteFolder(any(File.class));
        verify(productMapper).deleteBatchIds(any());
    }

    @Test
    @DisplayName("修改产品不换图：只更新行")
    void updateWithoutImageOnlyUpdatesRow() {
        Product product = new Product();
        product.setId(1);

        Result result = productService.update(null, product);

        assertThat(result.getCode()).isEqualTo(Code.UPDATE_OK);
        verify(productMapper).updateById(product);
        verify(fileUtil, never()).deleteFolder(any());
    }

    @Test
    @DisplayName("修改产品换图：删旧图 + 生成新路径后再更新")
    void updateWithImageReplacesOldImage() {
        MultipartFile image = mock(MultipartFile.class);
        Product product = new Product();
        product.setId(1);
        product.setImg("old.jpg");
        when(storageProperties.getProductPath("old.jpg")).thenReturn("/tmp/old.jpg");
        when(fileUtil.defineDirectory(any(), any(), any(), any(), any()))
                .thenReturn(Collections.singletonList("new.jpg"));

        Result result = productService.update(image, product);

        assertThat(result.getCode()).isEqualTo(Code.UPDATE_OK);
        verify(fileUtil).deleteFolder(any(File.class));
        assertThat(product.getImg()).isEqualTo("new.jpg");
        verify(productMapper).updateById(product);
    }

    @Test
    @DisplayName("分页查询：直接委托 Mapper，不额外拼装")
    void selectPageDelegatesToMapper() {
        Product condition = new Product();
        Page<ProductVO> page = new Page<>(1, 5);
        when(productMapper.selectByCondition(any(), eq(condition))).thenReturn(page);

        assertThat(productService.selectPage(1, 5, condition)).isSameAs(page);
    }

    @Test
    @DisplayName("按 id 查询：取分页结果第一条")
    void selectByIdReturnsFirstRecord() {
        ProductVO vo = new ProductVO();
        vo.setId(10);
        Page<ProductVO> page = new Page<>(1, 1);
        page.setRecords(new ArrayList<>(Collections.singletonList(vo)));
        when(productMapper.selectByCondition(any(), any())).thenReturn(page);

        assertThat(productService.selectById(10).getId()).isEqualTo(10);
    }
}
