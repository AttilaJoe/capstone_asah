import argon2 from "argon2";
import jwt from "jsonwebtoken";
import { config } from "./config.js";

export async function verifyPassword(password, encodedHash) {
  try {
    return await argon2.verify(encodedHash, password);
  } catch {
    return false;
  }
}

export function createAccessToken(userId, username) {
  return jwt.sign(
    { username },
    config.jwtSecret,
    {
      algorithm: config.jwtAlgorithm,
      subject: String(userId),
      expiresIn: `${config.accessTokenExpireMinutes}m`,
    },
  );
}

export function decodeAccessToken(token) {
  return jwt.verify(token, config.jwtSecret, {
    algorithms: [config.jwtAlgorithm],
  });
}
