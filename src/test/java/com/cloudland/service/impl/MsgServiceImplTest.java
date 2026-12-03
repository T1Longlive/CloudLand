package com.cloudland.service.impl;

import com.baomidou.mybatisplus.core.metadata.IPage;
import com.baomidou.mybatisplus.extension.plugins.pagination.Page;
import com.cloudland.mapper.MsgMapper;
import com.cloudland.pojo.Msg;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.InjectMocks;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class MsgServiceImplTest {

    @Mock
    private MsgMapper msgMapper;

    @InjectMocks
    private MsgServiceImpl msgService;

    @Test
    @DisplayName("留言分页：条件与分页参数原样传给 Mapper")
    void selectPageDelegatesToMapper() {
        Msg condition = new Msg();
        Page<Msg> page = new Page<>(2, 10);
        when(msgMapper.selectByCondition(any(), eq(condition))).thenReturn(page);

        IPage<Msg> result = msgService.selectPage(2, 10, condition);

        assertThat(result).isSameAs(page);
    }
}
