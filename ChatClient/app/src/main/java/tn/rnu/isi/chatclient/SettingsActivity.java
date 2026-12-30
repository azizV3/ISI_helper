package tn.rnu.isi.chatclient;

import android.content.Intent;
import android.os.Bundle;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.Toast;

import androidx.appcompat.app.AlertDialog;
import androidx.appcompat.app.AppCompatActivity;
import androidx.appcompat.widget.Toolbar;

/**
 * Second screen: the address of the server.
 * Called with an Intent that carries the current address (TP 4, Bundle) and sends the new one
 * back to MainActivity with setResult (TP 4, IntentBundleDemo).
 */
public class SettingsActivity extends AppCompatActivity {

    public static final String EXTRA_SERVER_URL = "server_url";

    private EditText urlInput;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_settings);

        Toolbar toolbar = (Toolbar) findViewById(R.id.toolbar);
        setSupportActionBar(toolbar);
        getSupportActionBar().setDisplayHomeAsUpEnabled(true);   // back arrow

        urlInput = (EditText) findViewById(R.id.server_url_input);
        urlInput.setText(getIntent().getStringExtra(EXTRA_SERVER_URL));

        Button testButton = (Button) findViewById(R.id.test_button);
        testButton.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                testConnection();
            }
        });

        Button saveButton = (Button) findViewById(R.id.save_button);
        saveButton.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                Intent result = new Intent();
                result.putExtra(EXTRA_SERVER_URL, cleanUrl());
                setResult(RESULT_OK, result);
                finish();
            }
        });
    }

    @Override
    public boolean onSupportNavigateUp() {
        finish();
        return true;
    }

    // "192.168.1.5:8000" -> "http://192.168.1.5:8000"
    private String cleanUrl() {
        String url = urlInput.getText().toString().trim();
        if (url.length() > 0 && !url.startsWith("http://") && !url.startsWith("https://")) {
            url = "http://" + url;
        }
        return url;
    }

    private void testConnection() {
        String url = cleanUrl();
        if (url.length() == 0) {
            Toast.makeText(this, R.string.enter_url_toast, Toast.LENGTH_SHORT).show();
            return;
        }
        new ApiClient(url).checkHealth(new ApiClient.Callback<String>() {
            @Override
            public void onSuccess(String model) {
                Toast.makeText(SettingsActivity.this,
                        getString(R.string.connected_toast, model), Toast.LENGTH_LONG).show();
            }

            @Override
            public void onError(String message) {
                new AlertDialog.Builder(SettingsActivity.this)
                        .setTitle(R.string.error_title)
                        .setMessage(message)
                        .setPositiveButton(R.string.ok, null)
                        .show();
            }
        });
    }
}
