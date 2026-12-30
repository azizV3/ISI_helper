package tn.rnu.isi.chatclient;

import android.os.Handler;
import android.os.Looper;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.ConnectException;
import java.net.HttpURLConnection;
import java.net.SocketTimeoutException;
import java.net.URL;
import java.net.UnknownHostException;
import java.util.ArrayList;
import java.util.List;

/**
 * Everything that talks to the Python server.
 *
 * Same idea as the DownloadService of TP 5.2: HttpURLConnection, run in a Thread, and the result is
 * handed back to the screen with a Handler (TP 2, ProgressBar) because only the main thread may
 * touch the views. All callbacks below are therefore called on the main thread.
 */
public class ApiClient {

    // ---------------------------------------------------------------- callbacks
    public interface Callback<T> {
        void onSuccess(T result);
        void onError(String message);
    }

    public interface StreamListener {
        void onStatus(String status);          // "Turn 1: Thinking Process", "Executing Tool Call: ..."
        void onToken(String token);            // a piece of the answer
        void onMessageEnd(String finalText);   // one bubble finished (text without tool JSON, may be "")
        void onDone();                         // whole answer finished (or stopped)
        void onError(String message);
    }

    // one running stream; lets the screen cancel it
    public static class StreamHandle {
        volatile boolean cancelled = false;
        volatile HttpURLConnection connection = null;

        // Closes the connection. The server keeps working and still saves the answer.
        public void cancel() {
            cancelled = true;
            final HttpURLConnection c = connection;
            if (c != null) {
                new Thread(new Runnable() {
                    @Override
                    public void run() {
                        c.disconnect();
                    }
                }).start();
            }
        }
    }

    private interface Job<T> {
        T run() throws Exception;
    }

    // ---------------------------------------------------------------- state
    private String baseUrl;
    private final Handler ui = new Handler(Looper.getMainLooper());

    public ApiClient(String baseUrl) {
        setBaseUrl(baseUrl);
    }

    public void setBaseUrl(String url) {
        url = url.trim();
        while (url.endsWith("/")) {
            url = url.substring(0, url.length() - 1);
        }
        this.baseUrl = url;
    }

    // ---------------------------------------------------------------- the calls

    /** GET /health -> name of the model */
    public void checkHealth(Callback<String> callback) {
        async(new Job<String>() {
            @Override
            public String run() throws Exception {
                JSONObject o = new JSONObject(request("GET", "/health", null));
                return o.optString("model", "?");
            }
        }, callback);
    }

    /** GET /conversations */
    public void listConversations(Callback<List<Conversation>> callback) {
        async(new Job<List<Conversation>>() {
            @Override
            public List<Conversation> run() throws Exception {
                JSONArray array = new JSONArray(request("GET", "/conversations", null));
                List<Conversation> list = new ArrayList<Conversation>();
                for (int i = 0; i < array.length(); i++) {
                    JSONObject o = array.getJSONObject(i);
                    String title = o.isNull("title") ? "" : o.getString("title");
                    list.add(new Conversation(o.getLong("id"), title));
                }
                return list;
            }
        }, callback);
    }

    /** POST /conversations -> id of the new conversation */
    public void createConversation(Callback<Long> callback) {
        async(new Job<Long>() {
            @Override
            public Long run() throws Exception {
                JSONObject o = new JSONObject(request("POST", "/conversations", "{}"));
                return o.getLong("id");
            }
        }, callback);
    }

    /** GET /conversations/{id}/messages */
    public void getMessages(final long conversationId, Callback<List<ChatMessage>> callback) {
        async(new Job<List<ChatMessage>>() {
            @Override
            public List<ChatMessage> run() throws Exception {
                JSONArray array = new JSONArray(request("GET", "/conversations/" + conversationId + "/messages", null));
                List<ChatMessage> list = new ArrayList<ChatMessage>();
                for (int i = 0; i < array.length(); i++) {
                    JSONObject o = array.getJSONObject(i);
                    list.add(new ChatMessage(o.getString("role"), o.getString("content")));
                }
                return list;
            }
        }, callback);
    }

    /** PUT /conversations/{id} */
    public void renameConversation(final long conversationId, final String title, Callback<Boolean> callback) {
        async(new Job<Boolean>() {
            @Override
            public Boolean run() throws Exception {
                request("PUT", "/conversations/" + conversationId, new JSONObject().put("title", title).toString());
                return Boolean.TRUE;
            }
        }, callback);
    }

    /** DELETE /conversations/{id} */
    public void deleteConversation(final long conversationId, Callback<Boolean> callback) {
        async(new Job<Boolean>() {
            @Override
            public Boolean run() throws Exception {
                request("DELETE", "/conversations/" + conversationId, null);
                return Boolean.TRUE;
            }
        }, callback);
    }

    /** POST /conversations/{id}/stop : tells the server to stop writing the answer (Stop button) */
    public void stopGeneration(final long conversationId) {
        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    request("POST", "/conversations/" + conversationId + "/stop", "{}");
                } catch (Exception ignored) {
                    // nothing to do, the stream will tell what happened
                }
            }
        }).start();
    }

    /**
     * POST /conversations/{id}/chat : sends the message and reads the answer while it is being written.
     * The server answers with one JSON object per line, for example:
     *   {"type":"status","data":"Turn 1: Thinking Process"}
     *   {"type":"token","data":"Hel"}
     *   {"type":"message_end","data":"Hello!"}
     *   {"type":"turn_complete"}
     */
    public StreamHandle streamChat(final long conversationId, final String message, final StreamListener listener) {
        final StreamHandle handle = new StreamHandle();

        new Thread(new Runnable() {
            @Override
            public void run() {
                HttpURLConnection conn = null;
                try {
                    conn = open("POST", "/conversations/" + conversationId + "/chat");
                    handle.connection = conn;
                    conn.setReadTimeout(60000);   // the server sends a keep-alive line every 15 s
                    writeBody(conn, new JSONObject().put("message", message).toString());

                    int code = conn.getResponseCode();
                    if (code != 200) {
                        throw new IOException(errorText(code, readAll(conn.getErrorStream())));
                    }

                    BufferedReader reader = new BufferedReader(new InputStreamReader(conn.getInputStream(), "UTF-8"));
                    String line;
                    boolean finished = false;
                    while ((line = reader.readLine()) != null) {
                        if (handle.cancelled) {
                            return;
                        }
                        if (line.trim().length() == 0) {
                            continue;
                        }
                        JSONObject event = new JSONObject(line);
                        String type = event.getString("type");
                        final String data = event.optString("data", "");

                        if (type.equals("status")) {
                            post(handle, new Runnable() {
                                @Override
                                public void run() {
                                    listener.onStatus(data);
                                }
                            });
                        } else if (type.equals("token")) {
                            post(handle, new Runnable() {
                                @Override
                                public void run() {
                                    listener.onToken(data);
                                }
                            });
                        } else if (type.equals("message_end")) {
                            post(handle, new Runnable() {
                                @Override
                                public void run() {
                                    listener.onMessageEnd(data);
                                }
                            });
                        } else if (type.equals("turn_complete") || type.equals("stopped")) {
                            finished = true;
                            post(handle, new Runnable() {
                                @Override
                                public void run() {
                                    listener.onDone();
                                }
                            });
                            break;
                        } else if (type.equals("error")) {
                            finished = true;
                            post(handle, new Runnable() {
                                @Override
                                public void run() {
                                    listener.onError(data);
                                }
                            });
                            break;
                        }
                        // "tool_result" and "ping" are not shown
                    }
                    if (!finished && !handle.cancelled) {
                        post(handle, new Runnable() {
                            @Override
                            public void run() {
                                listener.onError("The connection closed before the answer was finished. "
                                        + "Use Refresh in the menu in a moment to see it.");
                            }
                        });
                    }
                } catch (final Exception e) {
                    post(handle, new Runnable() {
                        @Override
                        public void run() {
                            listener.onError(friendly(e));
                        }
                    });
                } finally {
                    if (conn != null) {
                        conn.disconnect();
                    }
                }
            }
        }).start();

        return handle;
    }

    // ---------------------------------------------------------------- helpers

    // runs the job in a Thread, gives the result back on the main thread
    private <T> void async(final Job<T> job, final Callback<T> callback) {
        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    final T result = job.run();
                    ui.post(new Runnable() {
                        @Override
                        public void run() {
                            callback.onSuccess(result);
                        }
                    });
                } catch (final Exception e) {
                    ui.post(new Runnable() {
                        @Override
                        public void run() {
                            callback.onError(friendly(e));
                        }
                    });
                }
            }
        }).start();
    }

    // posts to the main thread unless the stream was cancelled meanwhile
    private void post(final StreamHandle handle, final Runnable action) {
        ui.post(new Runnable() {
            @Override
            public void run() {
                if (!handle.cancelled) {
                    action.run();
                }
            }
        });
    }

    private HttpURLConnection open(String method, String path) throws IOException {
        URL url = new URL(baseUrl + path);
        HttpURLConnection conn = (HttpURLConnection) url.openConnection();
        conn.setRequestMethod(method);
        conn.setConnectTimeout(8000);
        conn.setReadTimeout(20000);
        conn.setRequestProperty("Accept", "application/json");
        return conn;
    }

    private void writeBody(HttpURLConnection conn, String json) throws IOException {
        conn.setDoOutput(true);
        conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");
        OutputStream out = conn.getOutputStream();
        out.write(json.getBytes("UTF-8"));
        out.close();
    }

    // one normal request/response (everything except the chat stream)
    private String request(String method, String path, String jsonBody) throws IOException {
        HttpURLConnection conn = open(method, path);
        try {
            if (jsonBody != null) {
                writeBody(conn, jsonBody);
            }
            int code = conn.getResponseCode();
            if (code >= 400) {
                throw new IOException(errorText(code, readAll(conn.getErrorStream())));
            }
            return readAll(conn.getInputStream());
        } finally {
            conn.disconnect();
        }
    }

    private static String readAll(InputStream in) throws IOException {
        if (in == null) {
            return "";
        }
        ByteArrayOutputStream buffer = new ByteArrayOutputStream();
        byte[] chunk = new byte[4096];
        int n;
        while ((n = in.read(chunk)) != -1) {
            buffer.write(chunk, 0, n);
        }
        in.close();
        return buffer.toString("UTF-8");
    }

    // FastAPI errors look like {"detail": "..."}
    private static String errorText(int code, String body) {
        try {
            return new JSONObject(body).getString("detail");
        } catch (Exception e) {
            return "Server error (HTTP " + code + ")";
        }
    }

    private String friendly(Exception e) {
        if (e instanceof ConnectException || e instanceof UnknownHostException || e instanceof SocketTimeoutException) {
            return "Cannot reach the server at " + baseUrl + ". Is it running, and is the address right (menu > Settings)?";
        }
        String m = e.getMessage();
        return (m == null || m.length() == 0) ? e.getClass().getSimpleName() : m;
    }
}
