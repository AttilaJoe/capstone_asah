const required = ["DATABASE_URL", "JWT_SECRET"];
for (const key of required) {
  if (!process.env[key]) throw new Error(`Environment variable ${key} is required`);
}
if (process.env.JWT_SECRET.length < 32) {
  throw new Error("JWT_SECRET must contain at least 32 characters");
}

export const config = {
  appName: process.env.APP_NAME || "UD Untung Lestari API",
  appEnv: process.env.APP_ENV || "development",
  databaseUrl: process.env.DATABASE_URL,
  jwtSecret: process.env.JWT_SECRET,
  jwtAlgorithm: process.env.JWT_ALGORITHM || "HS256",
  accessTokenExpireMinutes: Number(process.env.ACCESS_TOKEN_EXPIRE_MINUTES || 60),
  corsOrigins: (process.env.CORS_ORIGINS || "http://localhost:3000")
    .split(",").map((origin) => origin.trim()).filter(Boolean),
  modelApiUrl: (process.env.MODEL_API_URL ||
    "https://untung-lestari-ai.livelysea-2207ed92.indonesiacentral.azurecontainerapps.io").replace(/\/$/, ""),
  aiServiceTimeoutMs: Number(process.env.AI_SERVICE_TIMEOUT_SECONDS || 90) * 1000,
};
