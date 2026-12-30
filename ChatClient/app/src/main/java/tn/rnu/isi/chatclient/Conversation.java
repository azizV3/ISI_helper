package tn.rnu.isi.chatclient;

import java.io.Serializable;

// One entry of the conversation list in the drawer.
public class Conversation implements Serializable {
    private static final long serialVersionUID = 1L;

    public long id;
    public String title;   // "" when the server has no title yet

    public Conversation(long id, String title) {
        this.id = id;
        this.title = title;
    }

    public String getDisplayTitle() {
        return (title == null || title.length() == 0) ? "New chat" : title;
    }

    // The ArrayAdapter of the ListView shows toString() (see TP 2, ListView)
    @Override
    public String toString() {
        return getDisplayTitle();
    }
}
