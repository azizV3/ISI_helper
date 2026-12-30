package tn.rnu.isi.chatclient;

import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.DialogInterface;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.util.Log;
import android.view.ContextMenu;
import android.view.Gravity;
import android.view.Menu;
import android.view.MenuItem;
import android.view.View;
import android.widget.AdapterView;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.ListView;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import androidx.appcompat.app.AlertDialog;
import androidx.appcompat.app.AppCompatActivity;
import androidx.appcompat.widget.Toolbar;
import androidx.drawerlayout.widget.DrawerLayout;

import java.util.ArrayList;
import java.util.List;

/**
 * The whole chat screen: Toolbar + DrawerLayout (TP 2.3), a ListView of bubbles (TP 2),
 * option menu and context menus (TP 2.2), dialogs and toasts (TP 2.1).
 *
 * The conversations live on the server. A "new chat" is only created on the server when the first
 * message is sent, so no empty conversations pile up.
 */
public class MainActivity extends AppCompatActivity {

    private static final String TAG = "ChatClient";

    private static final int REQUEST_SETTINGS = 1;

    private static final int MENU_RENAME = 1;
    private static final int MENU_DELETE = 2;
    private static final int MENU_COPY = 3;

    private static final String PREFS = "chat_prefs";
    private static final String PREF_SERVER_URL = "server_url";
    private static final String DEFAULT_SERVER_URL = "http://10.0.2.2:8000";   // the PC, seen from the emulator

    // views
    private DrawerLayout drawer;
    private Toolbar toolbar;
    private ListView messagesList;
    private ListView conversationsList;
    private View emptyView;
    private TextView statusText;
    private ProgressBar progress;
    private EditText input;
    private Button sendButton;

    // data
    private ApiClient api;
    private String serverUrl;
    private final List<Conversation> conversations = new ArrayList<Conversation>();
    private final List<ChatMessage> messages = new ArrayList<ChatMessage>();
    private ArrayAdapter<Conversation> conversationAdapter;
    private MessageAdapter messageAdapter;

    // state
    private long currentId = -1;                    // -1 = new chat, not created on the server yet
    private boolean streaming = false;              // an answer is being received
    private ChatMessage bubble = null;              // the assistant bubble that is being filled
    private ApiClient.StreamHandle streamHandle = null;

    // ------------------------------------------------------------------ lifecycle (TP 1)

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);
        Log.i(TAG, "onCreate");

        SharedPreferences prefs = getSharedPreferences(PREFS, MODE_PRIVATE);
        serverUrl = prefs.getString(PREF_SERVER_URL, DEFAULT_SERVER_URL);
        api = new ApiClient(serverUrl);

        toolbar = (Toolbar) findViewById(R.id.toolbar);
        drawer = (DrawerLayout) findViewById(R.id.drawer_layout);
        messagesList = (ListView) findViewById(R.id.messages_list);
        conversationsList = (ListView) findViewById(R.id.conversations_list);
        emptyView = findViewById(R.id.empty_text);
        statusText = (TextView) findViewById(R.id.status_text);
        progress = (ProgressBar) findViewById(R.id.progress);
        input = (EditText) findViewById(R.id.input);
        sendButton = (Button) findViewById(R.id.send_button);
        Button newChatButton = (Button) findViewById(R.id.new_chat_button);

        // Toolbar + hamburger icon that opens the drawer (TP 2.3)
        setSupportActionBar(toolbar);
        toolbar.setNavigationOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View view) {
                drawer.openDrawer(Gravity.START);
            }
        });

        // list of messages
        messageAdapter = new MessageAdapter(this, messages);
        messagesList.setAdapter(messageAdapter);
        messagesList.setEmptyView(emptyView);
        registerForContextMenu(messagesList);        // long press on a bubble -> Copy

        // list of conversations (ArrayAdapter shows Conversation.toString())
        // our own row layout (item_conversation.xml): same ArrayAdapter, just a nicer TextView
        conversationAdapter = new ArrayAdapter<Conversation>(this,
                R.layout.item_conversation, R.id.conversation_title, conversations);
        conversationsList.setAdapter(conversationAdapter);
        conversationsList.setOnItemClickListener(new AdapterView.OnItemClickListener() {
            @Override
            public void onItemClick(AdapterView<?> parent, View view, int position, long id) {
                openConversation(conversations.get(position));
            }
        });
        registerForContextMenu(conversationsList);   // long press on a conversation -> Rename / Delete

        newChatButton.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                startNewChat();
            }
        });

        sendButton.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                if (streaming) {
                    stopAnswer();
                } else {
                    sendMessage();
                }
            }
        });

        showTitle();
        loadConversations();
    }

    @Override
    protected void onStart() {
        super.onStart();
        Log.i(TAG, "onStart");
        // coming back to the app: the answer may have been finished by the server meanwhile
        if (currentId != -1 && !streaming) {
            loadMessages(currentId);
        }
    }

    @Override
    protected void onStop() {
        super.onStop();
        Log.i(TAG, "onStop");
        // The app is no longer visible: drop the connection. The server does not care, it finishes the
        // answer and saves it; onStart() fetches it.
        if (streaming) {
            cancelStreamLocally();
        }
    }

    @Override
    public void onBackPressed() {
        if (drawer.isDrawerOpen(Gravity.START)) {
            drawer.closeDrawers();
        } else {
            super.onBackPressed();
        }
    }

    // ------------------------------------------------------------------ option menu (TP 2.2 / 2.3)

    @Override
    public boolean onCreateOptionsMenu(Menu menu) {
        getMenuInflater().inflate(R.menu.menu_main, menu);
        return true;
    }

    @Override
    public boolean onOptionsItemSelected(MenuItem item) {
        int id = item.getItemId();
        if (id == R.id.action_new_chat) {
            startNewChat();
            return true;
        } else if (id == R.id.action_refresh) {
            loadConversations();
            if (currentId != -1 && !streaming) {
                loadMessages(currentId);
            }
            return true;
        } else if (id == R.id.action_settings) {
            // TP 4: start another Activity, with the current address in the Intent
            Intent intent = new Intent(this, SettingsActivity.class);
            intent.putExtra(SettingsActivity.EXTRA_SERVER_URL, serverUrl);
            startActivityForResult(intent, REQUEST_SETTINGS);
            return true;
        }
        return super.onOptionsItemSelected(item);
    }

    // TP 4: the result sent back by SettingsActivity
    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQUEST_SETTINGS && resultCode == RESULT_OK && data != null) {
            String newUrl = data.getStringExtra(SettingsActivity.EXTRA_SERVER_URL);
            if (newUrl != null && newUrl.length() > 0 && !newUrl.equals(serverUrl)) {
                serverUrl = newUrl;
                getSharedPreferences(PREFS, MODE_PRIVATE).edit().putString(PREF_SERVER_URL, serverUrl).apply();
                api.setBaseUrl(serverUrl);
                startNewChat();
                loadConversations();
            }
        }
    }

    // ------------------------------------------------------------------ context menus (TP 2.2)

    @Override
    public void onCreateContextMenu(ContextMenu menu, View v, ContextMenu.ContextMenuInfo menuInfo) {
        super.onCreateContextMenu(menu, v, menuInfo);
        AdapterView.AdapterContextMenuInfo info = (AdapterView.AdapterContextMenuInfo) menuInfo;

        // "v" tells which list the long press happened on
        if (v.getId() == R.id.conversations_list) {
            menu.setHeaderTitle(conversations.get(info.position).getDisplayTitle());
            menu.add(0, MENU_RENAME, 1, R.string.rename);
            menu.add(0, MENU_DELETE, 2, R.string.delete);
        } else if (v.getId() == R.id.messages_list) {
            menu.add(0, MENU_COPY, 1, R.string.copy);
        }
    }

    @Override
    public boolean onContextItemSelected(MenuItem item) {
        AdapterView.AdapterContextMenuInfo info = (AdapterView.AdapterContextMenuInfo) item.getMenuInfo();
        int id = item.getItemId();

        if (id == MENU_RENAME) {
            askRename(conversations.get(info.position));
            return true;
        } else if (id == MENU_DELETE) {
            askDelete(conversations.get(info.position));
            return true;
        } else if (id == MENU_COPY) {
            ClipboardManager clipboard = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
            clipboard.setPrimaryClip(ClipData.newPlainText("message", messages.get(info.position).text));
            Toast.makeText(this, R.string.copied, Toast.LENGTH_SHORT).show();
            return true;
        }
        return super.onContextItemSelected(item);
    }

    // ------------------------------------------------------------------ conversations

    private void loadConversations() {
        api.listConversations(new ApiClient.Callback<List<Conversation>>() {
            @Override
            public void onSuccess(List<Conversation> list) {
                conversations.clear();
                conversations.addAll(list);
                conversationAdapter.notifyDataSetChanged();
                showTitle();
            }

            @Override
            public void onError(String message) {
                Toast.makeText(MainActivity.this, message, Toast.LENGTH_LONG).show();
            }
        });
    }

    private void startNewChat() {
        if (streaming) {
            cancelStreamLocally();
        }
        currentId = -1;
        messages.clear();
        messageAdapter.notifyDataSetChanged();
        showTitle();
        drawer.closeDrawers();
    }

    private void openConversation(Conversation conversation) {
        if (streaming) {
            cancelStreamLocally();
        }
        currentId = conversation.id;
        messages.clear();
        messageAdapter.notifyDataSetChanged();
        showTitle();
        drawer.closeDrawers();
        loadMessages(conversation.id);
    }

    private void loadMessages(final long conversationId) {
        api.getMessages(conversationId, new ApiClient.Callback<List<ChatMessage>>() {
            @Override
            public void onSuccess(List<ChatMessage> list) {
                if (currentId != conversationId || streaming) {
                    return;   // the user went somewhere else meanwhile
                }
                messages.clear();
                messages.addAll(list);
                messageAdapter.notifyDataSetChanged();
                scrollToBottom();
            }

            @Override
            public void onError(String message) {
                Toast.makeText(MainActivity.this, message, Toast.LENGTH_LONG).show();
            }
        });
    }

    private void showTitle() {
        String title = getString(R.string.new_chat);
        for (Conversation c : conversations) {
            if (c.id == currentId) {
                title = c.getDisplayTitle();
            }
        }
        if (getSupportActionBar() != null) {
            getSupportActionBar().setTitle(title);
        }
    }

    // Dialog with an input field (TP 2.1)
    private void askRename(final Conversation conversation) {
        final EditText box = new EditText(this);
        box.setText(conversation.title);
        box.setSelectAllOnFocus(true);

        new AlertDialog.Builder(this)
                .setTitle(R.string.rename)
                .setView(box)
                .setPositiveButton(R.string.ok, new DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(DialogInterface dialog, int which) {
                        String title = box.getText().toString().trim();
                        if (title.length() == 0) {
                            return;
                        }
                        api.renameConversation(conversation.id, title, new ApiClient.Callback<Boolean>() {
                            @Override
                            public void onSuccess(Boolean ok) {
                                loadConversations();
                            }

                            @Override
                            public void onError(String message) {
                                showError(message);
                            }
                        });
                    }
                })
                .setNegativeButton(R.string.cancel, null)
                .show();
    }

    // Yes / No dialog (TP 2.1, DialogBoxYesNo)
    private void askDelete(final Conversation conversation) {
        new AlertDialog.Builder(this)
                .setTitle(R.string.delete_title)
                .setMessage(R.string.delete_message)
                .setPositiveButton(R.string.yes, new DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(DialogInterface dialog, int which) {
                        api.deleteConversation(conversation.id, new ApiClient.Callback<Boolean>() {
                            @Override
                            public void onSuccess(Boolean ok) {
                                if (conversation.id == currentId) {
                                    startNewChat();
                                }
                                loadConversations();
                            }

                            @Override
                            public void onError(String message) {
                                showError(message);
                            }
                        });
                    }
                })
                .setNegativeButton(R.string.no, null)
                .show();
    }

    // Dialog with one OK button (TP 2.1, DialogBoxOk)
    private void showError(String message) {
        new AlertDialog.Builder(this)
                .setTitle(R.string.error_title)
                .setMessage(message)
                .setPositiveButton(R.string.ok, null)
                .show();
    }

    // ------------------------------------------------------------------ sending and receiving

    private void sendMessage() {
        final String text = input.getText().toString().trim();
        if (text.length() == 0) {
            Toast.makeText(this, R.string.empty_message_toast, Toast.LENGTH_SHORT).show();
            return;
        }
        input.setText("");

        messages.add(new ChatMessage(ChatMessage.USER, text));
        messageAdapter.notifyDataSetChanged();
        scrollToBottom();
        bubble = null;
        setStreaming(true);
        showStatus("Connecting...");

        if (currentId == -1) {
            // first message of a new chat: create it on the server, then send
            api.createConversation(new ApiClient.Callback<Long>() {
                @Override
                public void onSuccess(Long id) {
                    if (!streaming) {
                        return;   // cancelled meanwhile
                    }
                    currentId = id;
                    startStream(text);
                }

                @Override
                public void onError(String message) {
                    setStreaming(false);
                    showError(message);
                }
            });
        } else {
            startStream(text);
        }
    }

    private void startStream(String text) {
        streamHandle = api.streamChat(currentId, text, new ApiClient.StreamListener() {

            @Override
            public void onStatus(String status) {
                showStatus(status);
            }

            @Override
            public void onToken(String token) {
                if (bubble == null) {
                    bubble = new ChatMessage(ChatMessage.ASSISTANT, "");
                    messages.add(bubble);
                }
                bubble.text += token;
                messageAdapter.notifyDataSetChanged();
            }

            @Override
            public void onMessageEnd(String finalText) {
                // The server tells the final text of this bubble (tool calls removed).
                if (finalText.length() == 0) {
                    if (bubble != null) {
                        messages.remove(bubble);
                    }
                } else {
                    if (bubble == null) {
                        bubble = new ChatMessage(ChatMessage.ASSISTANT, "");
                        messages.add(bubble);
                    }
                    bubble.text = finalText;
                }
                bubble = null;
                messageAdapter.notifyDataSetChanged();
            }

            @Override
            public void onDone() {
                setStreaming(false);
                loadConversations();   // the server gave a title to a new conversation
            }

            @Override
            public void onError(String message) {
                setStreaming(false);
                loadConversations();
                showError(message);
            }
        });
    }

    // Stop button: ask the server to stop, it then ends the stream with "stopped" -> onDone()
    private void stopAnswer() {
        if (currentId != -1) {
            api.stopGeneration(currentId);
        }
    }

    // leaves the screen / switches conversation: just drop the connection
    private void cancelStreamLocally() {
        if (streamHandle != null) {
            streamHandle.cancel();
            streamHandle = null;
        }
        setStreaming(false);
    }

    private void setStreaming(boolean value) {
        streaming = value;
        sendButton.setText(value ? R.string.stop : R.string.send);
        sendButton.setBackgroundResource(value ? R.drawable.button_stop : R.drawable.button_send);   // red while streaming
        progress.setVisibility(value ? View.VISIBLE : View.GONE);
        if (!value) {
            statusText.setVisibility(View.GONE);
            bubble = null;
        }
    }

    private void showStatus(String status) {
        statusText.setText(status);
        statusText.setVisibility(View.VISIBLE);
    }

    private void scrollToBottom() {
        if (messageAdapter.getCount() > 0) {
            messagesList.setSelection(messageAdapter.getCount() - 1);
        }
    }
}
