package com.cloudland.controller;

import com.cloudland.controller.result.Code;
import com.cloudland.controller.result.Result;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.multipart.MultipartException;

/**
 * 全局异常处理。
 *
 * 上传接口（/land、/product）要求 multipart/form-data。
 * 若请求根本不是 multipart（例如 Postman 未选择文件、或客户端误发 JSON），
 * Spring 会抛 MultipartException；默认会落到 500 并打印堆栈。
 * 这里统一转成 400，明确告知调用方请求格式不对。
 */
@RestControllerAdvice
public class GlobalExceptionHandler {

    @ExceptionHandler(MultipartException.class)
    public ResponseEntity<Result> handleMultipart(MultipartException e) {
        return ResponseEntity.status(HttpStatus.BAD_REQUEST)
                .body(Result.failure(Code.ADD_ERR, "请求必须为 multipart/form-data，且需选择上传文件"));
    }
}
