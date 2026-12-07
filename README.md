# Projector Shutter Control

A single Python script that controls the projectors over PJLink and opens or closes the physical shutter in front of the SL projectors.

It uses only the Python standard library, so nothing needs installing. It needs **Python 3.7 or newer**.

## Devices

| Name        | IP            | Device              | Notes                     |
|-------------|---------------|---------------------|---------------------------|
| `sl-bottom` | 192.168.0.216 | SL Bottom Projector | Behind shutter            |
| `sl-top`    | 192.168.0.217 | SL Top Projector    | Behind shutter            |
| `projector` | 192.168.0.219 | Projector           |                           |
| (shutter)   | 192.168.0.218 | SL Pi Shutter       | HTTP POST `:8000/open`, `/close` |

## Usage

Projector names aren't case-sensitive. Give any combination of names, or use `all`. If you give no names, the command applies to every projector.

```sh
./projector_control.py list                      # show configured devices
./projector_control.py status                    # power / blank state of all projectors
./projector_control.py on sl-bottom sl-top       # power on any combination
./projector_control.py off all                   # power off everything
./projector_control.py blank sl-top              # blank (AV mute) a projector
./projector_control.py unblank all               # unblank
./projector_control.py shutter close             # shutter only
./projector_control.py shutter open
./projector_control.py close                     # blank both SL projectors, then close the shutter
./projector_control.py open                      # open the shutter, then unblank both SL projectors
```

Commands go to all the selected projectors at the same time. The script exits with `0` if everything succeeded and `1` if anything failed, so other scripts or show control can check the result.

## Configuration

Edit the `PROJECTORS` list and the `SHUTTER` setting at the top of `projector_control.py`:

- `name`: the short name you type on the command line
- `ip` / `port`: the projector's address (PJLink normally uses port 4352)
- `password`: PJLink password, or `None` if the projector doesn't use one. If this is `None`, the script uses the `PJLINK_PASSWORD` environment variable instead.
- `shutter`: `True` for projectors that sit behind the physical shutter. The `open` and `close` commands act on these projectors.

The Mitsubishi SL projectors use the PJLink password `admin`.

## Notes

- `blank` mutes both picture and sound. For picture only, change `"31"`/`"30"` to `"11"`/`"10"` in `blank()` and `unblank()`.
- A projector that is warming up or cooling down may reject commands with `ERR3`. Wait and try again.
- If you see `authentication failed`, the PJLink password is wrong.
- If you see `No route to host` or `connection failed`, the projector can't be reached: it may be off the network, on a different IP, or in a standby mode that turns its network off.
