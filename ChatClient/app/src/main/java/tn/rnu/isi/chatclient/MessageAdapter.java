package tn.rnu.isi.chatclient;

import android.content.Context;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.BaseAdapter;
import android.widget.TextView;

import java.util.List;

// Feeds the ListView of the chat. Two row layouts: my messages (right) and the bot's (left).
public class MessageAdapter extends BaseAdapter {

    private final List<ChatMessage> items;
    private final LayoutInflater inflater;

    public MessageAdapter(Context context, List<ChatMessage> items) {
        this.items = items;
        this.inflater = LayoutInflater.from(context);
    }

    @Override
    public int getCount() {
        return items.size();
    }

    @Override
    public Object getItem(int position) {
        return items.get(position);
    }

    @Override
    public long getItemId(int position) {
        return position;
    }

    @Override
    public int getViewTypeCount() {
        return 2;
    }

    @Override
    public int getItemViewType(int position) {
        return items.get(position).isUser() ? 0 : 1;
    }

    @Override
    public View getView(int position, View convertView, ViewGroup parent) {
        ChatMessage message = items.get(position);
        if (convertView == null) {
            int layout = message.isUser() ? R.layout.item_message_user : R.layout.item_message_assistant;
            convertView = inflater.inflate(layout, parent, false);
        }
        TextView text = (TextView) convertView.findViewById(R.id.message_text);
        text.setText(message.text);
        return convertView;
    }
}
