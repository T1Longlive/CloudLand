package com.cloudland.service.impl;

import com.baomidou.mybatisplus.extension.plugins.pagination.Page;
import com.cloudland.config.StorageProperties;
import com.cloudland.controller.result.Code;
import com.cloudland.controller.result.Result;
import com.cloudland.mapper.CloudLandFileMapper;
import com.cloudland.mapper.LandMapper;
import com.cloudland.pojo.CloudLandFile;
import com.cloudland.pojo.Land;
import com.cloudland.pojo.vo.LandVO;
import com.cloudland.util.FileUtil;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.InjectMocks;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.web.multipart.MultipartFile;

import java.io.File;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * 土地服务的文件编排与分页组装测试。
 *
 * <p>这些逻辑的共性是「数据库写入成功但文件/元数据没跟上」：
 * 单看接口返回是成功的，只有检查 cloudland_file 的落库次数与路径前缀才能发现问题。
 */
@ExtendWith(MockitoExtension.class)
class LandServiceImplTest {

    @Mock
    private LandMapper landMapper;
    @Mock
    private CloudLandFileMapper cloudLandFileMapper;
    @Mock
    private FileUtil fileUtil;
    @Mock
    private StorageProperties storageProperties;

    @InjectMocks
    private LandServiceImpl landService;

    @Test
    @DisplayName("新增土地：先落库拿到自增 id，再按 id 写压缩包 + 图片元数据")
    void saveNewLandPersistsZipAndImages() {
        Land land = new Land();
        when(landMapper.insert(any(Land.class))).thenAnswer(invocation -> {
            ((Land) invocation.getArgument(0)).setId(7);
            return 1;
        });
        when(fileUtil.defineDirectory(any(), any(), any(), any(), any()))
                .thenReturn(Arrays.asList("云用地_7.zip", Arrays.asList("a.jpg", "b.jpg")));

        Result result = landService.save(null, null, land);

        assertThat(result.getCode()).isEqualTo(Code.ADD_OK);
        verify(landMapper).insert(land);
        // 1 个压缩包 + 2 张图片
        verify(cloudLandFileMapper, times(3)).insert(any(CloudLandFile.class));
    }

    @Test
    @DisplayName("修改土地：走 updateById，不重复插入土地")
    void saveExistingLandUpdates() {
        Land land = new Land();
        land.setId(9);
        when(fileUtil.defineDirectory(any(), any(), any(), any(), any()))
                .thenReturn(Arrays.asList("云用地_9.zip", Collections.emptyList()));

        landService.save(null, null, land);

        verify(landMapper).updateById(land);
        verify(landMapper, org.mockito.Mockito.never()).insert(any(Land.class));
    }

    @Test
    @DisplayName("删除土地：先删库，再逐个删除本地目录")
    void deleteRemovesRowsAndFolders() {
        when(storageProperties.getLandDir(1)).thenReturn("/tmp/land-1");
        when(storageProperties.getLandDir(2)).thenReturn("/tmp/land-2");

        Result result = landService.delete(new Integer[]{1, 2});

        assertThat(result.getCode()).isEqualTo(Code.DELETE_OK);
        verify(landMapper).deleteBatchIds(Arrays.asList(1, 2));
        verify(fileUtil, times(2)).deleteFolder(any(File.class));
    }

    @Test
    @DisplayName("修改土地但不换文件：只更新字段，不碰文件表")
    void updateWithoutFilesOnlyUpdatesRow() {
        Land land = new Land();
        land.setId(9);

        Result result = landService.update(null, null, land);

        assertThat(result.getCode()).isEqualTo(Code.UPDATE_OK);
        verify(landMapper).updateById(land);
        verify(cloudLandFileMapper, org.mockito.Mockito.never()).delete(any());
    }

    @Test
    @DisplayName("修改土地并换图片：先清旧图片元数据与目录，再重新落库")
    void updateWithImagesReplacesOldFiles() {
        Land land = new Land();
        land.setId(9);
        MultipartFile[] images = new MultipartFile[]{mock(MultipartFile.class)};
        when(storageProperties.getLandImagesDir(9)).thenReturn("/tmp/land-9/images");
        when(fileUtil.defineDirectory(any(), any(), any(), any(), any()))
                .thenReturn(Arrays.asList("云用地_9.zip", Collections.emptyList()));

        Result result = landService.update(null, images, land);

        assertThat(result.getCode()).isEqualTo(Code.UPDATE_OK);
        verify(fileUtil).deleteFolder(any(File.class));
        verify(cloudLandFileMapper).delete(any());
        verify(landMapper).updateById(land);
    }

    @Test
    @DisplayName("分页组装：图片与资料路径都加上 Land_{id} 前缀")
    void selectPagePrefixesFilePaths() {
        Land condition = new Land();
        LandVO vo = new LandVO();
        vo.setId(10);
        Page<LandVO> page = new Page<>(1, 5);
        page.setRecords(new ArrayList<>(Collections.singletonList(vo)));
        when(landMapper.selectByCondition(any(), eq(condition))).thenReturn(page);

        CloudLandFile image = new CloudLandFile();
        image.setPath("a.jpg");
        when(cloudLandFileMapper.selectList(any()))
                .thenReturn(new ArrayList<>(Collections.singletonList(image)));
        CloudLandFile zip = new CloudLandFile();
        zip.setPath("z.zip");
        when(cloudLandFileMapper.selectOne(any())).thenReturn(zip);

        Page<LandVO> result = landService.selectPage(1, 5, condition);

        assertThat(result.getRecords()).hasSize(1);
        assertThat(result.getRecords().get(0).getImageFiles().get(0).getPath())
                .isEqualTo("Land_10/Images/a.jpg");
        assertThat(result.getRecords().get(0).getLandFiles().getPath())
                .isEqualTo("Land_10/z.zip");
    }

    @Test
    @DisplayName("按 id 查询：复用分页组装逻辑，返回第一条")
    void selectByIdReturnsFirstRecord() {
        LandVO vo = new LandVO();
        vo.setId(10);
        Page<LandVO> page = new Page<>(1, 1);
        page.setRecords(new ArrayList<>(Collections.singletonList(vo)));
        when(landMapper.selectByCondition(any(), any())).thenReturn(page);
        when(cloudLandFileMapper.selectList(any())).thenReturn(new ArrayList<>());
        CloudLandFile zip = new CloudLandFile();
        zip.setPath("z.zip");
        when(cloudLandFileMapper.selectOne(any())).thenReturn(zip);

        LandVO result = landService.selectById(10);

        assertThat(result.getId()).isEqualTo(10);
    }
}
