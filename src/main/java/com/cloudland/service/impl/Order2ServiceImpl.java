package com.cloudland.service.impl;

import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.baomidou.mybatisplus.core.metadata.IPage;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.baomidou.mybatisplus.extension.plugins.pagination.Page;
import com.baomidou.mybatisplus.extension.service.impl.ServiceImpl;
import com.cloudland.Interceptor.MyInterceptor;
import com.cloudland.controller.result.Code;
import com.cloudland.controller.result.Msg;
import com.cloudland.controller.result.Result;
import com.cloudland.mapper.CloudLandFileMapper;
import com.cloudland.mapper.LandMapper;
import com.cloudland.mapper.Order2Mapper;
import com.cloudland.mapper.ProductMapper;
import com.cloudland.pojo.CloudLandFile;
import com.cloudland.pojo.Land;
import com.cloudland.pojo.Order2;
import com.cloudland.pojo.Product;
import com.cloudland.pojo.User;
import com.cloudland.pojo.vo.LandVO;
import com.cloudland.pojo.vo.OrderVO;
import com.cloudland.service.IOrder2Service;
import com.cloudland.util.DownloadUtil;
import com.cloudland.util.OrderExporter;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import javax.annotation.Resource;
import javax.servlet.http.HttpServletRequest;
import javax.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.concurrent.TimeUnit;

@Service
public class Order2ServiceImpl extends ServiceImpl<Order2Mapper, Order2> implements IOrder2Service {
    @Resource
    private LandMapper landMapper;
    @Resource
    private ProductMapper productMapper;
    @Resource
    private Order2Mapper orderMapper;
    @Resource
    private CloudLandFileMapper cloudLandFileMapper;
    @Resource
    private OrderExporter orderExporter;
    @Resource
    private DownloadUtil downloadUtil;
    @Resource
    private HttpServletRequest request;

    @Resource
    private StringRedisTemplate stringRedisTemplate;

    private static final String TRADE_KEY_PREFIX = "alipay:trade:";

    /** 当前登录用户 ID（由 MyInterceptor 注入；免认证路径下为 null） */
    private Integer currentUserId() {
        Object id = request.getAttribute(MyInterceptor.ATTR_USER_ID);
        return id instanceof Integer ? (Integer) id : null;
    }

    /** 当前登录用户权限（0 客户 / 1 员工 / 2 管理员） */
    private Integer currentUserPower() {
        Object power = request.getAttribute(MyInterceptor.ATTR_USER_POWER);
        return power instanceof Integer ? (Integer) power : null;
    }

    /** 是否具备后台管理权限（power >= 1） */
    private boolean isStaff() {
        Integer power = currentUserPower();
        return power != null && power >= 1;
    }

    @Override
    public IPage<OrderVO> selectPage(int pageNum, int pageSize, Order2 order) {
        List<OrderVO> orderVOS;
        Page<OrderVO> orderVOPage;
        if (order.getNum() != null && order.getNum() == -1) {
            orderVOPage = orderMapper.selectByCondition(new Page<>(pageNum, pageSize), order);
            orderVOS = orderVOPage.getRecords();
            for (OrderVO orderVO : orderVOS) {
                QueryWrapper<CloudLandFile> imgWrapper = Wrappers.query();
                imgWrapper.eq("land_id", orderVO.getPId());
                imgWrapper.eq("type", 0);
                List<CloudLandFile> imgList = cloudLandFileMapper.selectList(imgWrapper);
                imgList.get(0).setPath("Land_" + orderVO.getPId() + "/Images/" + imgList.get(0).getPath());
                orderVO.setImg(imgList.get(0).getPath());
            }
        } else {
            orderVOPage = orderMapper.selectByCondition2(new Page<>(pageNum, pageSize), order);
        }
        return orderVOPage;
    }

    public Result selectOrder(User user) {
        // 归属校验：普通用户只能查看自己的订单；员工/管理员可按传入 id 查询
        Integer uid = currentUserId();
        if (!isStaff() && uid != null) {
            user.setId(uid);
        }
        QueryWrapper<Order2> queryWrapper = new QueryWrapper<>();
        queryWrapper.eq("u_id", user.getId());
        queryWrapper.eq("del", 0);
        queryWrapper.orderByDesc("id");
        List<Order2> order2s = orderMapper.selectList(queryWrapper);
        List<OrderVO> orderVOS = new ArrayList<>();
        for (Order2 order2 : order2s) {
            OrderVO orderVO = new OrderVO();
            orderVO.setId(order2.getId());
            orderVO.setPId(order2.getPId());
            orderVO.setNum(order2.getNum());
            orderVO.setUId(order2.getUId());
            orderVO.setCreateTime(order2.getCreateTime());
            orderVO.setPayTime(order2.getPayTime());
            orderVO.setStatus(order2.getStatus());
            if (orderVO.getNum() == -1) {
                LandVO landVO = landMapper.selectById(order2.getPId());
                if (landVO == null) continue;
                QueryWrapper<CloudLandFile> imgWrapper = Wrappers.query();
                imgWrapper.eq("land_id", landVO.getId());
                imgWrapper.eq("type", 0);
                List<CloudLandFile> imgList = cloudLandFileMapper.selectList(imgWrapper);
                imgList.get(0).setPath("Land_" + landVO.getId() + "/Images/" + imgList.get(0).getPath());
                landVO.setImageFiles(imgList);
                orderVO.setPrice(landVO.getPrice());
                orderVO.setProductName(landVO.getLandName());
                orderVO.setImg(imgList.get(0).getPath());
            } else {
                Product product = productMapper.selectById(order2.getPId());
                if (product == null) continue;
                orderVO.setPrice(product.getPrice());
                orderVO.setProductName(product.getProductName());
                orderVO.setImg(product.getImg());
            }
            orderVOS.add(orderVO);
        }
        return new Result(Code.SELECT_OK, orderVOS, Msg.SELECT_OK);
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public Result updateOrder(Integer[] ids, Integer status, Boolean time) {
        LocalDateTime currentDateTime = LocalDateTime.now();
        for (Integer id : ids) {
            Order2 order = orderMapper.selectById(id);
            order.setStatus(status);
            if (Boolean.TRUE.equals(time)) {
                order.setPayTime(currentDateTime);
            }
            orderMapper.updateById(order);
        }
        return new Result(Code.UPDATE_OK, null, Msg.UPDATE_OK);
    }

    @Override
    public void getOrder(HttpServletResponse response, Order2 order) throws IOException {
        List<OrderVO> orderVOS;
        int type = 0;
        if (order.getNum() != null && order.getNum() == -1) {
            orderVOS = orderMapper.selectOrder(order);
            for (OrderVO orderVO : orderVOS) {
                QueryWrapper<CloudLandFile> imgWrapper = Wrappers.query();
                imgWrapper.eq("land_id", orderVO.getPId());
                imgWrapper.eq("type", 0);
                List<CloudLandFile> imgList = cloudLandFileMapper.selectList(imgWrapper);
                imgList.get(0).setPath("Land_" + orderVO.getPId() + "/Images/" + imgList.get(0).getPath());
                orderVO.setImg(imgList.get(0).getPath());
                orderVO.setNum(1);
            }
        } else {
            orderVOS = orderMapper.selectOrder2(order);
            type = 1;
        }
        orderExporter.exportToExcel(orderVOS, type);
        String name = type == 0 ? "云用地_用地订单.xlsx" : "云用地_产品订单.xlsx";
        downloadUtil.getFile(name, response);
    }

    @Transactional(rollbackFor = Exception.class)
    public Result deleteOrder(Integer id) {
        Order2 order = orderMapper.selectById(id);
        if (order == null) {
            return new Result(Code.DELETE_ERR, null, Msg.DELETE_ERR);
        }
        // 归属校验：普通用户只能删除自己的订单；员工/管理员可删除任意订单（后台管理能力）
        Integer uid = currentUserId();
        if (!isStaff() && (uid == null || !uid.equals(order.getUId()))) {
            return new Result(Code.POWER_ERR, null, Msg.POWER_ERR);
        }
        if (order.getPayTime() != null && Integer.valueOf(1).equals(order.getStatus())) {
            // 已支付订单只做软删：不回补库存、不释放土地（资源已实际消耗）
            order.setDel(1);
            orderMapper.updateById(order);
        } else {
            if (Integer.valueOf(-1).equals(order.getNum())) {
                // 释放土地也必须是条件更新：只有仍是「已锁定(0)」才置回「可租(1)」。
                // 否则删单与别人刚发起的租地并发时，会把别人刚锁定的土地误释放。
                landMapper.update(null, Wrappers.<Land>update()
                        .eq("id", order.getPId())
                        .eq("status", 0)
                        .set("status", 1));
            } else if (order.getNum() != null && order.getNum() > 0) {
                // 原子回补：num = num + n 由数据库完成，避免「读-算-写回」在并发删单时互相覆盖。
                // 产品可能已被删除（历史订单/后台清理），此时 affected rows = 0，不需要额外判空。
                productMapper.update(null, Wrappers.<Product>update()
                        .eq("id", order.getPId())
                        .setSql("num = num + " + order.getNum()));
            }
            orderMapper.deleteById(order);
        }
        return new Result(Code.DELETE_OK, null, Msg.DELETE_OK);
    }

    @Override
    public BigDecimal calcTotalAmount(Integer[] orderIds) {
        if (orderIds == null || orderIds.length == 0) {
            throw new RuntimeException("未选择订单");
        }
        BigDecimal total = BigDecimal.ZERO;
        for (Integer orderId : orderIds) {
            Order2 order = orderMapper.selectById(orderId);
            if (order == null) {
                throw new RuntimeException("订单不存在: orderId=" + orderId);
            }
            // 仅允许未支付订单参与支付（防已支付/已退单订单重复支付）
            if (order.getStatus() == null || order.getStatus() != 0) {
                throw new RuntimeException("订单状态异常，仅未支付订单可支付: orderId=" + orderId);
            }
            if (order.getNum() != null && order.getNum() == -1) {
                // 土地订单：整块地一单一租，金额 = land.price（与 selectOrder 的 OrderVO.price 组装规则一致）
                LandVO land = landMapper.selectById(order.getPId());
                if (land == null || land.getPrice() == null) {
                    throw new RuntimeException("土地信息异常: landId=" + order.getPId());
                }
                total = total.add(BigDecimal.valueOf(land.getPrice()));
            } else {
                // 产品订单：金额 = product.price × num
                Product product = productMapper.selectById(order.getPId());
                if (product == null || product.getPrice() == null || order.getNum() == null) {
                    throw new RuntimeException("产品信息异常: productId=" + order.getPId());
                }
                total = total.add(BigDecimal.valueOf(product.getPrice())
                        .multiply(BigDecimal.valueOf(order.getNum())));
            }
        }
        return total;
    }

    @Override
    public void saveTradeMapping(String outTradeNo, Integer[] orderIds) {
        // 归属校验：普通用户只能支付自己的订单；员工/管理员可代支付任意订单
        Integer uid = currentUserId();
        if (!isStaff() && uid != null) {
            for (Integer orderId : orderIds) {
                Order2 order = orderMapper.selectById(orderId);
                if (order == null || !uid.equals(order.getUId())) {
                    throw new RuntimeException("订单归属校验失败: orderId=" + orderId);
                }
            }
        }
        try {
            String json = new ObjectMapper().writeValueAsString(orderIds);
            stringRedisTemplate.opsForValue().set(TRADE_KEY_PREFIX + outTradeNo, json, 30, TimeUnit.MINUTES);
        } catch (Exception e) {
            throw new RuntimeException("保存交易映射失败", e);
        }
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void handlePaySuccess(String outTradeNo) {
        String json = stringRedisTemplate.opsForValue().get(TRADE_KEY_PREFIX + outTradeNo);
        if (json == null) return;
        try {
            Integer[] orderIds = new ObjectMapper().readValue(json, Integer[].class);
            updateOrder(orderIds, 1, true);
            stringRedisTemplate.delete(TRADE_KEY_PREFIX + outTradeNo);
        } catch (Exception e) {
            throw new RuntimeException("处理支付成功回调失败", e);
        }
    }

    @Transactional(rollbackFor = Exception.class)
    public Result addOrder(Order2 order) {
        // 归属校验：普通用户只能为自己下单；员工/管理员可代录订单
        Integer uid = currentUserId();
        if (!isStaff() && uid != null) {
            order.setUId(uid);
        }
        if (order.getNum() == -1) {
            // 原子锁地：把"先读 status 再写 status"合成一条带条件的 UPDATE。
            // 并发下两个请求可能都读到 status=1，但只有第一行更新成功（affected rows=1），
            // 另一个拿到 0 必须失败——否则同一块地会被租出去两次。
            int locked = landMapper.update(null, Wrappers.<Land>update()
                    .eq("id", order.getPId())
                    .eq("status", 1)
                    .set("status", 0));
            if (locked == 0) {
                return new Result(Code.ADD_ERR, null, Msg.ADD_ERR);
            }
        } else {
            Product product = productMapper.selectById(order.getPId());
            // 先做一次快速校验，给用户明确的失败原因；真正的并发安全靠下面的条件更新。
            if (product == null
                    || order.getNum() == null || order.getNum() <= 0
                    || !Integer.valueOf(1).equals(product.getStatus())
                    || product.getNum() == null || product.getNum() < order.getNum()) {
                return new Result(Code.ADD_ERR, null, Msg.ADD_ERR);
            }
            // 原子扣减：把「判断库存是否充足」和「扣减」合成一条 UPDATE。
            // 并发下两个请求即使都读到旧库存，也只有第一个能更新成功（affected rows=1），
            // 另一个拿到 0 必须失败 —— 否则就是超卖 / 丢失更新。
            int deducted = productMapper.update(null, Wrappers.<Product>update()
                    .eq("id", order.getPId())
                    .eq("status", 1)
                    .ge("num", order.getNum())
                    .setSql("num = num - " + order.getNum()));
            if (deducted == 0) {
                return new Result(Code.ADD_ERR, null, Msg.ADD_ERR);
            }
        }
        LocalDateTime currentDateTime = LocalDateTime.now();
        order.setCreateTime(currentDateTime);
        order.setStatus(0);
        order.setDel(0);
        orderMapper.insert(order);
        return new Result(Code.ADD_OK, null, Msg.ADD_OK);
    }
}
