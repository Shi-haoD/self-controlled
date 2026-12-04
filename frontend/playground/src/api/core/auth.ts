import { baseRequestClient, requestClient } from '#/api/request';

export namespace AuthApi {
  /** 登录接口参数 */
  export interface LoginParams {
    password?: string;
    username?: string;
  }

  /** 登录接口返回值 */
  export interface LoginResult {
    accessToken: string;
    /** 是否需要强制修改密码（首次登录 / 管理员重置密码后） */
    mustChangePassword?: boolean;
  }

  /** 修改密码参数 */
  export interface ChangePasswordParams {
    old_password: string;
    new_password: string;
  }

  export interface RefreshTokenResult {
    data: string;
    status: number;
  }
}

/**
 * 登录
 */
export async function loginApi(data: AuthApi.LoginParams) {
  return requestClient.post<AuthApi.LoginResult>('/v1/auth/login', data, {
    withCredentials: true,
  });
}

/**
 * 刷新accessToken
 */
export async function refreshTokenApi() {
  return baseRequestClient.post<AuthApi.RefreshTokenResult>(
    '/v1/auth/refresh',
    null,
    {
      withCredentials: true,
    },
  );
}

/**
 * 退出登录
 */
export async function logoutApi() {
  return baseRequestClient.post('/v1/auth/logout', null, {
    withCredentials: true,
  });
}

/**
 * 获取用户权限码
 */
export async function getAccessCodesApi() {
  return requestClient.get<string[]>('/v1/auth/codes');
}

/**
 * 修改当前登录用户密码
 * 鉴权：登录态；后端校验原密码，长度 ≥8 且不能与原密码相同
 */
export async function changePassword(data: AuthApi.ChangePasswordParams) {
  return requestClient.post('/v1/auth/change-password', data);
}

/**
 * 管理员重置指定用户密码
 * 鉴权：system.user.resetPwd 权限；返回一次性的临时明文密码
 */
export async function adminResetPassword(uid: number | string) {
  return requestClient.post<{ password: string }>(
    `/v1/admin/users/${uid}/reset-password`,
  );
}
