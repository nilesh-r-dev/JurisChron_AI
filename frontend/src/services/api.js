import axios from "axios";

const client = axios.create({
  baseURL: "/api",
  timeout: 420000
});

export async function api(path, method = "GET", data) {
  try {
    const response = await client.request({
      url: path,
      method,
      data
    });
    return response.data;
  } catch (error) {
    if (error.response?.data?.code === "JC_AUTH_REQUIRED") window.dispatchEvent(new Event("jc-auth-expired"));

    const detail = error.response?.data?.detail;
    throw new Error(
      typeof detail === "string"
        ? detail
        : detail
          ? JSON.stringify(detail)
          : error.response
            ? "HTTP " + error.response.status
            : "Cannot connect to the backend."
    );
  }
}
