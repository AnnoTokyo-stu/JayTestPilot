package org.jaytestpilot.counterpilot;

import android.app.Activity;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.content.pm.ApplicationInfo;
import java.io.FileOutputStream;
import java.io.IOException;
import android.os.Bundle;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

public final class CounterActivity extends Activity {
    private int count;
    private TextView value;

    @Override
    public void onCreate(Bundle state) {
        super.onCreate(state);
        count = getPreferences(MODE_PRIVATE).getInt("count", 0);
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        layout.setPadding(48, 48, 48, 48);
        value = new TextView(this);
        value.setTextSize(30);
        showCount();
        layout.addView(value);
        Button increment = new Button(this);
        increment.setText("Increment");
        increment.setContentDescription("Increment counter");
        increment.setOnClickListener(view -> {
            count += 1;
            getPreferences(MODE_PRIVATE).edit().putInt("count", count).commit();
            showCount();
        });
        layout.addView(increment);
        Button reset = new Button(this);
        reset.setText("Reset");
        reset.setContentDescription("Reset counter");
        reset.setOnClickListener(view -> {
            count = 0;
            getPreferences(MODE_PRIVATE).edit().putInt("count", 0).commit();
            showCount();
        });
        layout.addView(reset);
        setContentView(layout);
        if ((getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) != 0) {
            layout.getViewTreeObserver().addOnGlobalLayoutListener(() -> {
                if (count != 2 || layout.getWidth() == 0 || layout.getHeight() == 0) return;
                Bitmap panel = Bitmap.createBitmap(layout.getWidth(), layout.getHeight(), Bitmap.Config.ARGB_8888);
                Canvas canvas = new Canvas(panel);
                canvas.drawColor(Color.BLACK);
                layout.draw(canvas);
                try (FileOutputStream stream = openFileOutput("panel.png", MODE_PRIVATE)) {
                    panel.compress(Bitmap.CompressFormat.PNG, 100, stream);
                } catch (IOException failure) {
                    deleteFile("panel.png");
                } finally {
                    panel.recycle();
                }
            });
        }
    }

    private void showCount() {
        value.setText("Count: " + count);
    }
}
