package tn.rnu.isi.chatclient;

import java.io.Serializable;

// One bubble on the screen. Serializable like the Person class of TP 4.
public class ChatMessage implements Serializable {
    private static final long serialVersionUID = 1L;

    public static final String USER = "user";
    public static final String ASSISTANT = "assistant";

    public String role;
    public String text;

    public ChatMessage(String role, String text) {
        this.role = role;
        this.text = text;
    }

    public boolean isUser() {
        return USER.equals(role);
    }
}
